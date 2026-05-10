import sys

import numpy as np
from django.core.management.base import BaseCommand
from django.db.models import Avg, Count, Max, StdDev, Value
from django.db.models.functions import Coalesce
from bi.models import DimContenedor, FactOperacionDiaria
import os
import joblib

try:
    from sklearn.cluster import KMeans
    from sklearn.preprocessing import StandardScaler
    SKLEARN_OK = True
except ImportError:
    SKLEARN_OK = False

# ─── Configuración ────────────────────────────────────────────────────────────

N_CLUSTERS = 3
RANDOM_STATE = 42
BATCH_SIZE = 200

# Etiquetas ordenadas de menor a mayor nivel de llenado
LABELS = ['Baja Prioridad', 'Normal', 'Crítico']


class Command(BaseCommand):
    help = 'K-Means sobre DimContenedor: clasifica en Baja Prioridad / Normal / Crítico'

    # ─── Utilidades ───────────────────────────────────────────────────────────

    def _bar(self, current: int, total: int, prefix: str = '', width: int = 45) -> None:
        pct = current / total if total else 1.0
        filled = int(width * pct)
        bar = '█' * filled + '░' * (width - filled)
        self.stdout.write(
            f'\r    {prefix} |{bar}| {pct:5.1%} ({current:,}/{total:,})',
            ending='',
        )
        self.stdout.flush()
        if current >= total:
            self.stdout.write('')

    # ─── Paso 1: Extracción de features ───────────────────────────────────────

    def _extract_features(self) -> list[dict]:
        """Agrega nivel_llenado_inicial_porcentaje por contenedor desde FactOperacionDiaria."""
        self.stdout.write(self.style.HTTP_INFO('\n⟳  Extrayendo features de FactOperacionDiaria...'))

        stats = list(
            FactOperacionDiaria.objects
            .values('id_contenedor_id')
            .annotate(
                media_nivel=Avg('nivel_llenado_inicial_porcentaje'),
                max_nivel=Max('nivel_llenado_inicial_porcentaje'),
                # Coalesce → 0.0 si el contenedor tiene una sola operación
                std_nivel=Coalesce(
                    StdDev('nivel_llenado_inicial_porcentaje'),
                    Value(0.0),
                ),
                total_ops=Count('id_operacion'),
            )
            .order_by()   # elimina ORDER BY implícito y mejora la query
        )

        if not stats:
            self.stderr.write(self.style.ERROR(
                '    FactOperacionDiaria está vacía. '
                'Ejecuta primero: python manage.py seed_dss'
            ))
            sys.exit(1)

        medias = [float(s['media_nivel']) for s in stats]
        maxes  = [float(s['max_nivel'])   for s in stats]
        stds   = [float(s['std_nivel'])   for s in stats]

        self.stdout.write(f'    Contenedores con datos : {len(stats):,}')
        self.stdout.write(
            f'    media_nivel  → min={min(medias):5.1f}  '
            f'max={max(medias):5.1f}  μ={sum(medias)/len(medias):5.1f}'
        )
        self.stdout.write(
            f'    max_nivel    → min={min(maxes):5.1f}  '
            f'max={max(maxes):5.1f}  μ={sum(maxes)/len(maxes):5.1f}'
        )
        self.stdout.write(
            f'    std_nivel    → min={min(stds):5.2f}  '
            f'max={max(stds):5.2f}  μ={sum(stds)/len(stds):5.2f}'
        )

        return stats

    # ─── Paso 2: K-Means ──────────────────────────────────────────────────────

    def _run_kmeans(
        self, stats: list[dict]
    ) -> tuple[np.ndarray, np.ndarray, dict, np.ndarray, np.ndarray]:
        """
        Escala las features, entrena KMeans y devuelve:
          uuids, labels, label_map, centers_orig, sorted_cluster_ids
        """
        self.stdout.write(self.style.HTTP_INFO(
            f'\n🔬  Ajustando K-Means (k={N_CLUSTERS}, random_state={RANDOM_STATE})...'
        ))

        uuids = np.array([s['id_contenedor_id'] for s in stats])

        # Feature matrix: [media_nivel, max_nivel, std_nivel]
        X = np.array(
            [[float(s['media_nivel']), float(s['max_nivel']), float(s['std_nivel'])]
             for s in stats],
            dtype=float,
        )

        scaler = StandardScaler()
        X_scaled = scaler.fit_transform(X)

        kmeans = KMeans(n_clusters=N_CLUSTERS, random_state=RANDOM_STATE, n_init=10)
        labels = kmeans.fit_predict(X_scaled)

        # Congelar el cerebro y su escalador
        os.makedirs('ml_models', exist_ok=True)
        joblib.dump(kmeans, 'ml_models/kmeans_modelo.pkl')
        joblib.dump(scaler, 'ml_models/kmeans_scaler.pkl')

        self.stdout.write(f'    Inercia final   : {kmeans.inertia_:,.1f}')
        self.stdout.write(f'    Iteraciones     : {kmeans.n_iter_}')

        # Proyectar centroides al espacio original para ordenarlos por nivel
        centers_orig = scaler.inverse_transform(kmeans.cluster_centers_)

        # Ordenar clústeres por media_nivel ascendente → asignar etiquetas
        sorted_ids = np.argsort(centers_orig[:, 0])   # col 0 = media_nivel
        label_map: dict[int, str] = {
            int(cluster_id): LABELS[rank]
            for rank, cluster_id in enumerate(sorted_ids)
        }

        return uuids, labels, label_map, centers_orig, sorted_ids

    # ─── Paso 3: Tabla de resultados ──────────────────────────────────────────

    def _print_stats(
        self,
        labels: np.ndarray,
        label_map: dict,
        centers_orig: np.ndarray,
        sorted_ids: np.ndarray,
    ) -> None:
        self.stdout.write(self.style.HTTP_INFO('\n📊  Composición de clústeres:'))

        w = max(len(l) for l in LABELS)
        sep = '    ' + '─' * (w + 46)
        header = (
            f"    {'Clúster':<{w}}  "
            f"{'Contenedores':>14}  "
            f"{'μ nivel':>9}  "
            f"{'max nivel':>10}  "
            f"{'σ nivel':>8}"
        )

        self.stdout.write(sep)
        self.stdout.write(header)
        self.stdout.write(sep)

        for rank, cluster_id in enumerate(sorted_ids):
            name   = LABELS[rank]
            count  = int(np.sum(labels == cluster_id))
            pct    = count / len(labels) * 100
            mu_c   = centers_orig[cluster_id, 0]
            max_c  = centers_orig[cluster_id, 1]
            std_c  = centers_orig[cluster_id, 2]

            color = (
                self.style.SUCCESS  if rank == 0 else
                self.style.WARNING  if rank == 1 else
                self.style.ERROR
            )
            self.stdout.write(color(
                f"    {name:<{w}}  "
                f"{count:>8,} ({pct:4.1f}%)  "
                f"{mu_c:>8.1f}%  "
                f"{max_c:>9.1f}%  "
                f"{std_c:>7.2f}"
            ))

        self.stdout.write(sep)

    # ─── Paso 4: Persistencia ─────────────────────────────────────────────────

    def _save_clusters(
        self, uuids: np.ndarray, labels: np.ndarray, label_map: dict
    ) -> None:
        self.stdout.write(self.style.HTTP_INFO(
            '\n💾  Guardando cluster_asignado en DimContenedor...'
        ))

        # Mapa UUID → etiqueta de texto
        uuid_to_label: dict[str, str] = {
            str(uid): label_map[int(lbl)]
            for uid, lbl in zip(uuids, labels)
        }

        contenedores = list(DimContenedor.objects.all())
        sin_datos = 0

        for c in contenedores:
            etiqueta = uuid_to_label.get(str(c.id_contenedor))
            if etiqueta:
                c.cluster_asignado = etiqueta
            else:
                # Contenedor sin operaciones → menor prioridad por defecto
                c.cluster_asignado = LABELS[0]
                sin_datos += 1

        total = len(contenedores)
        actualizados = 0
        for start in range(0, total, BATCH_SIZE):
            chunk = contenedores[start: start + BATCH_SIZE]
            DimContenedor.objects.bulk_update(chunk, ['cluster_asignado'])
            actualizados += len(chunk)
            self._bar(actualizados, total, 'bulk_update   ')

        self.stdout.write(f'\n    {total:,} contenedores actualizados')
        if sin_datos:
            self.stdout.write(self.style.WARNING(
                f'    ⚠  {sin_datos} contenedores sin operaciones → "Baja Prioridad"'
            ))

    # ─── Entry point ──────────────────────────────────────────────────────────

    def handle(self, *args, **options) -> None:
        if not SKLEARN_OK:
            self.stderr.write(self.style.ERROR(
                'scikit-learn no encontrado.\n'
                'Instálalo con: pip install scikit-learn'
            ))
            sys.exit(1)

        sep = '─' * 60
        self.stdout.write(self.style.SUCCESS(sep))
        self.stdout.write(self.style.SUCCESS('  K-Means DSS  —  Clasificación de Contenedores'))
        self.stdout.write(self.style.SUCCESS(
            f'  Features: media_nivel · max_nivel · std_nivel'
        ))
        self.stdout.write(self.style.SUCCESS(
            f'  Clústeres: {" | ".join(LABELS)}'
        ))
        self.stdout.write(self.style.SUCCESS(sep))

        stats = self._extract_features()
        uuids, labels, label_map, centers_orig, sorted_ids = self._run_kmeans(stats)
        self._print_stats(labels, label_map, centers_orig, sorted_ids)
        self._save_clusters(uuids, labels, label_map)

        

        self.stdout.write(self.style.SUCCESS(f'\n{sep}'))
        self.stdout.write(self.style.SUCCESS('  ✓  Clustering completado'))
        self.stdout.write(self.style.SUCCESS(f'{sep}\n'))
