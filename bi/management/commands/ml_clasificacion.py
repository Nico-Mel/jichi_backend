import sys
from datetime import date, timedelta

import numpy as np
from django.core.management.base import BaseCommand
from django.db.models import Avg, Count, Max, Q
import os
import joblib

try:
    from sklearn.metrics import accuracy_score, classification_report, confusion_matrix
    from sklearn.model_selection import train_test_split
    from sklearn.tree import DecisionTreeClassifier, export_text
    SKLEARN_OK = True
except ImportError:
    SKLEARN_OK = False

from bi.models import DimContenedor, FactAlertaCiudadana, FactOperacionDiaria

# ─── Configuración ────────────────────────────────────────────────────────────

BATCH_SIZE   = 200
RANDOM_STATE = 42
TEST_SIZE    = 0.20
MAX_DEPTH    = 5
RECENT_DAYS  = 30

ZONAS    = ['Equipetrol', 'Plan 3000', 'Villa 1ro de Mayo', 'Zona Norte']
ZONA_ENC = {zona: i for i, zona in enumerate(ZONAS)}

# Tipos de alerta que indican riesgo directo de desborde
TIPOS_CRITICOS = ['Contenedor lleno', 'Desbordamiento de basura']

LABEL_NAMES = {0: 'NO', 1: 'SÍ'}

# Columnas del vector X (orden importante para export_text)
FEATURE_NAMES = [
    'media_nivel',       # media histórica global de llenado
    'media_reciente',    # media de los últimos 30 días
    'max_reciente',      # máximo de los últimos 30 días
    'tendencia',         # media_reciente − media_nivel (positivo = aumentando)
    'alertas_total',     # total de alertas asociadas al contenedor
    'alertas_recientes', # alertas en los últimos 30 días
    'alertas_criticas',  # alertas de tipo crítico (desborde / lleno)
    'zona_enc',          # codificación ordinal de zona
]

# ─── Regla de etiquetado (ground truth) ─────────────────────────────────────
# Se usa para generar el target y supervisar el modelo.
# Un contenedor se clasifica como SÍ si:
#   a) su media histórica supera 72 % (alta densidad de uso sostenida), O
#   b) tuvo picos recientes ≥ 88 % acompañados de al menos 1 alerta crítica.
UMBRAL_MEDIA    = 72.0
UMBRAL_MAX_CRIT = 88.0


def _create_label(f: dict) -> int:
    if f['media_nivel'] >= UMBRAL_MEDIA:
        return 1
    if f['max_reciente'] >= UMBRAL_MAX_CRIT and f['alertas_criticas'] >= 1:
        return 1
    return 0


class Command(BaseCommand):
    help = (
        'Clasifica contenedores con riesgo de desborde (SÍ/NO) usando '
        'DecisionTreeClassifier y guarda el resultado en '
        'DimContenedor.riesgo_desborde_clasificacion'
    )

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

    # ─── Paso 1: Construcción de features ────────────────────────────────────

    def _load_features(self) -> tuple[dict[str, dict], list]:
        """
        Ejecuta 4 queries SQL y combina en memoria para obtener el vector
        de features por contenedor. Retorna (merged_dict, contenedores_list).
        """
        self.stdout.write(self.style.HTTP_INFO('\n⟳  Construyendo features por contenedor...'))

        today  = date.today()
        cutoff = today - timedelta(days=RECENT_DAYS)

        # ── Q1: media y máximo histórico (todos los días) ─────────────────────
        global_ops: dict[str, dict] = {
            str(r['id_contenedor_id']): r
            for r in (
                FactOperacionDiaria.objects
                .values('id_contenedor_id')
                .annotate(
                    media_nivel=Avg('nivel_llenado_inicial_porcentaje'),
                    max_nivel=Max('nivel_llenado_inicial_porcentaje'),
                )
                .order_by()
            )
        }
        self.stdout.write(f'    Q1 global ops        : {len(global_ops):,} contenedores')

        # ── Q2: stats recientes (últimos 30 días) ─────────────────────────────
        recent_ops: dict[str, dict] = {
            str(r['id_contenedor_id']): r
            for r in (
                FactOperacionDiaria.objects
                .filter(fecha__gte=cutoff)
                .values('id_contenedor_id')
                .annotate(
                    media_reciente=Avg('nivel_llenado_inicial_porcentaje'),
                    max_reciente=Max('nivel_llenado_inicial_porcentaje'),
                )
                .order_by()
            )
        }
        self.stdout.write(f'    Q2 recientes (30 d)  : {len(recent_ops):,} contenedores')

        # ── Q3: alertas totales + críticas por contenedor ─────────────────────
        all_alerts: dict[str, dict] = {
            str(r['id_contenedor_id']): r
            for r in (
                FactAlertaCiudadana.objects
                .filter(id_contenedor__isnull=False)
                .values('id_contenedor_id')
                .annotate(
                    alertas_total=Count('id_alerta'),
                    alertas_criticas=Count(
                        'id_alerta',
                        filter=Q(tipo_problema__in=TIPOS_CRITICOS),
                    ),
                )
                .order_by()
            )
        }
        self.stdout.write(f'    Q3 alertas totales   : {len(all_alerts):,} contenedores')

        # ── Q4: alertas en los últimos 30 días ────────────────────────────────
        recent_alerts: dict[str, dict] = {
            str(r['id_contenedor_id']): r
            for r in (
                FactAlertaCiudadana.objects
                .filter(
                    id_contenedor__isnull=False,
                    fecha_hora__date__gte=cutoff,
                )
                .values('id_contenedor_id')
                .annotate(alertas_recientes=Count('id_alerta'))
                .order_by()
            )
        }
        self.stdout.write(f'    Q4 alertas recientes : {len(recent_alerts):,} contenedores')

        # ── Merge ─────────────────────────────────────────────────────────────
        contenedores = list(DimContenedor.objects.all())
        merged: dict[str, dict] = {}

        for c in contenedores:
            uid = str(c.id_contenedor)
            g  = global_ops.get(uid, {})
            r  = recent_ops.get(uid, {})
            a  = all_alerts.get(uid, {})
            ra = recent_alerts.get(uid, {})

            media_global  = float(g.get('media_nivel',    0))
            media_rec     = float(r.get('media_reciente', media_global))  # fallback
            max_rec       = float(r.get('max_reciente',   float(g.get('max_nivel', 0))))

            merged[uid] = {
                'media_nivel':       media_global,
                'media_reciente':    media_rec,
                'max_reciente':      max_rec,
                'tendencia':         media_rec - media_global,
                'alertas_total':     float(a.get('alertas_total',    0)),
                'alertas_recientes': float(ra.get('alertas_recientes', 0)),
                'alertas_criticas':  float(a.get('alertas_criticas',  0)),
                'zona_enc':          float(ZONA_ENC.get(c.zona_barrio, 0)),
            }

        self.stdout.write(f'    Merge completado     : {len(merged):,} contenedores')
        return merged, contenedores

    # ─── Paso 2: Matrices X / y ───────────────────────────────────────────────

    def _build_matrices(
        self, merged: dict[str, dict]
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        self.stdout.write(self.style.HTTP_INFO('\n🔧  Generando matrices y etiquetas...'))

        uids = list(merged.keys())

        X = np.array(
            [[merged[uid][f] for f in FEATURE_NAMES] for uid in uids],
            dtype=np.float32,
        )

        y = np.array(
            [_create_label(merged[uid]) for uid in uids],
            dtype=np.int8,
        )

        ids = np.array(uids, dtype=object)

        n_si  = int(y.sum())
        n_no  = len(y) - n_si
        pct   = n_si / len(y) * 100

        self.stdout.write(f'    Etiqueta SÍ (riesgo) : {n_si:,} contenedores ({pct:.1f}%)')
        self.stdout.write(f'    Etiqueta NO          : {n_no:,} contenedores ({100 - pct:.1f}%)')
        self.stdout.write(
            f'    Umbrales de regla    : '
            f'media_global ≥ {UMBRAL_MEDIA} %  O  '
            f'(max_reciente ≥ {UMBRAL_MAX_CRIT} % Y alertas_criticas ≥ 1)'
        )

        return ids, X, y

    # ─── Paso 3: Entrenamiento ────────────────────────────────────────────────

    def _train(
        self, X: np.ndarray, y: np.ndarray
    ) -> tuple['DecisionTreeClassifier', dict]:
        self.stdout.write(self.style.HTTP_INFO(
            f'\n🌳  Entrenando DecisionTreeClassifier '
            f'(max_depth={MAX_DEPTH}, class_weight=balanced)...'
        ))

        X_train, X_test, y_train, y_test = train_test_split(
            X, y,
            test_size=TEST_SIZE,
            random_state=RANDOM_STATE,
            stratify=y,              # mantiene proporción SÍ/NO en ambos splits
        )

        dt = DecisionTreeClassifier(
            max_depth=MAX_DEPTH,
            min_samples_leaf=4,
            class_weight='balanced',  # penaliza más los falsos negativos
            random_state=RANDOM_STATE,
        )
        dt.fit(X_train, y_train)

        y_pred = dt.predict(X_test)

        metrics = {
            'accuracy': float(accuracy_score(y_test, y_pred)),
            'report':   classification_report(
                y_test, y_pred,
                target_names=['NO', 'SÍ'],
                output_dict=True,
            ),
            'cm':       confusion_matrix(y_test, y_pred),
            'n_train':  len(X_train),
            'n_test':   len(X_test),
        }

        return dt, metrics

    # ─── Paso 4: Métricas de clasificación ───────────────────────────────────

    def _print_metrics(self, metrics: dict) -> None:
        self.stdout.write(self.style.HTTP_INFO(
            f'\n📏  Métricas en conjunto de prueba ({int(TEST_SIZE * 100)}%):'
        ))

        acc = metrics['accuracy']
        rep = metrics['report']
        cm  = metrics['cm']

        acc_style = (
            self.style.SUCCESS if acc >= 0.85 else
            self.style.WARNING if acc >= 0.70 else
            self.style.ERROR
        )

        sep = '    ' + '─' * 56
        self.stdout.write(sep)
        self.stdout.write(acc_style(
            f"    Accuracy  : {acc:.4f}  "
            f"({'excelente' if acc >= 0.90 else 'bueno' if acc >= 0.75 else 'mejorable'})"
        ))
        self.stdout.write(
            f"    Train / Test : {metrics['n_train']:,} / {metrics['n_test']:,} registros"
        )
        self.stdout.write('')
        self.stdout.write(
            f"    {'Clase':<8} {'Precision':>10} {'Recall':>8} {'F1-Score':>10} {'Support':>9}"
        )
        self.stdout.write('    ' + '─' * 50)

        for label_name in ['NO', 'SÍ']:
            r = rep[label_name]
            self.stdout.write(
                f"    {label_name:<8} {r['precision']:>10.4f} {r['recall']:>8.4f} "
                f"{r['f1-score']:>10.4f} {r['support']:>9.0f}"
            )

        self.stdout.write('')
        self.stdout.write('    Matriz de confusión:')
        self.stdout.write(f"    {'':>20}  Pred NO  Pred SÍ")
        self.stdout.write(f"    {'Real NO':>20}  {cm[0, 0]:>7}  {cm[0, 1]:>7}")
        self.stdout.write(f"    {'Real SÍ':>20}  {cm[1, 0]:>7}  {cm[1, 1]:>7}")
        self.stdout.write(sep)

    # ─── Paso 5: Importancia de features ──────────────────────────────────────

    def _print_importances(self, dt: 'DecisionTreeClassifier') -> None:
        self.stdout.write(self.style.HTTP_INFO('\n📈  Importancia de features (Gini):'))

        importances = dt.feature_importances_
        pairs = sorted(zip(FEATURE_NAMES, importances), key=lambda t: -t[1])

        sep       = '    ' + '─' * 54
        bar_width = 26
        self.stdout.write(sep)
        for name, imp in pairs:
            pct    = imp * 100
            filled = int(bar_width * imp)
            bar    = '█' * filled + '░' * (bar_width - filled)
            self.stdout.write(f'    {name:<18}  {bar}  {pct:5.1f} %')
        self.stdout.write(sep)

    # ─── Paso 6: Reglas del árbol ─────────────────────────────────────────────

    def _print_tree_rules(self, dt: 'DecisionTreeClassifier') -> None:
        self.stdout.write(self.style.HTTP_INFO('\n🌿  Reglas de decisión (primeros 3 niveles):'))
        rules = export_text(dt, feature_names=list(FEATURE_NAMES), max_depth=3)
        for line in rules.splitlines():
            # Sustituir etiquetas numéricas por nombres legibles
            line = line.replace('class: 0', 'class: NO').replace('class: 1', 'class: SÍ')
            self.stdout.write(f'    {line}')

    # ─── Paso 7: Persistencia ─────────────────────────────────────────────────

    def _save_predictions(
        self,
        dt: 'DecisionTreeClassifier',
        ids: np.ndarray,
        X: np.ndarray,
        contenedores: list,
    ) -> None:
        self.stdout.write(self.style.HTTP_INFO(
            '\n💾  Guardando riesgo_desborde_clasificacion en DimContenedor...'
        ))

        preds = dt.predict(X)

        # Mapa UUID (str) → etiqueta 'SÍ' / 'NO'
        uid_to_label: dict[str, str] = {
            str(uid): LABEL_NAMES[int(pred)]
            for uid, pred in zip(ids, preds)
        }

        for c in contenedores:
            c.riesgo_desborde_clasificacion = uid_to_label.get(str(c.id_contenedor), 'NO')

        total    = len(contenedores)
        updated  = 0
        for start in range(0, total, BATCH_SIZE):
            chunk = contenedores[start: start + BATCH_SIZE]
            DimContenedor.objects.bulk_update(chunk, ['riesgo_desborde_clasificacion'])
            updated += len(chunk)
            self._bar(updated, total, 'bulk_update   ')

        n_si = sum(1 for v in uid_to_label.values() if v == 'SÍ')
        n_no = total - n_si
        self.stdout.write(f'\n    {total:,} contenedores actualizados')
        self.stdout.write(
            f'    Con riesgo SÍ : {n_si:,} ({n_si / total * 100:.1f}%)  │  '
            f'Sin riesgo NO : {n_no:,} ({n_no / total * 100:.1f}%)'
        )

    # ─── Entry point ──────────────────────────────────────────────────────────

    def handle(self, *args, **options) -> None:
        if not SKLEARN_OK:
            self.stderr.write(self.style.ERROR(
                'scikit-learn no encontrado.\n'
                'Instálalo con:  pip install scikit-learn'
            ))
            sys.exit(1)

        sep = '─' * 64
        self.stdout.write(self.style.SUCCESS(sep))
        self.stdout.write(self.style.SUCCESS(
            '  Clasificación de Riesgo de Desborde  —  DecisionTree'
        ))
        self.stdout.write(self.style.SUCCESS(
            '  Target  : riesgo_desborde_clasificacion  (SÍ | NO)'
        ))
        self.stdout.write(self.style.SUCCESS(
            f'  Features: {" · ".join(FEATURE_NAMES)}'
        ))
        self.stdout.write(self.style.SUCCESS(sep))

        merged, contenedores        = self._load_features()
        ids, X, y                   = self._build_matrices(merged)
        dt, metrics                 = self._train(X, y)
        self._print_metrics(metrics)
        self._print_importances(dt)
        self._print_tree_rules(dt)
        self._save_predictions(dt, ids, X, contenedores)

        # Congelar y guardar el cerebro
        os.makedirs('ml_models', exist_ok=True)
        joblib.dump(dt, 'ml_models/arbol_decision.pkl')
        self.stdout.write(self.style.SUCCESS('  🧠 Cerebro físico guardado en: ml_models/arbol_decision.pkl'))

        self.stdout.write(self.style.SUCCESS(f'\n{sep}'))
        self.stdout.write(self.style.SUCCESS('  ✓  Clasificación completada'))
        self.stdout.write(self.style.SUCCESS(f'{sep}\n'))
