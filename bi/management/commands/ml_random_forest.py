import sys
from decimal import Decimal

import numpy as np
from django.core.management.base import BaseCommand
import os
import joblib

try:
    from sklearn.ensemble import RandomForestRegressor
    from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
    from sklearn.model_selection import train_test_split
    SKLEARN_OK = True
except ImportError:
    SKLEARN_OK = False

from bi.models import FactOperacionDiaria

# ─── Hiperparámetros ──────────────────────────────────────────────────────────

RANDOM_STATE   = 42
TEST_SIZE      = 0.20
N_ESTIMATORS   = 150
MAX_DEPTH      = 12
MIN_SAMPLES    = 4
BATCH_SIZE     = 500

# ─── Codificación ordinal de zonas (RF no requiere OHE) ──────────────────────

ZONAS = ['Equipetrol', 'Plan 3000', 'Villa 1ro de Mayo', 'Zona Norte']
ZONA_ENC = {zona: i for i, zona in enumerate(ZONAS)}

# Orden de columnas en la matriz X
FEATURE_NAMES = ['nivel_llenado', 'dia_semana', 'zona_enc']


class Command(BaseCommand):
    help = (
        'Entrena RandomForestRegressor para predecir toneladas_recogidas '
        'y guarda el resultado en FactOperacionDiaria.prediccion_toneladas'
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

    # ─── Paso 1: Carga de datos ───────────────────────────────────────────────

    def _load_data(self) -> list[dict]:
        """
        Una sola query SQL con JOIN implícito al atravesar la FK id_contenedor.
        Se recuperan sólo las columnas necesarias para no saturar la memoria.
        """
        self.stdout.write(self.style.HTTP_INFO('\n⟳  Cargando FactOperacionDiaria con JOIN a DimContenedor...'))

        rows = list(
            FactOperacionDiaria.objects
            .values(
                'id_operacion',
                'fecha',
                'nivel_llenado_inicial_porcentaje',
                'toneladas_recogidas',
                'id_contenedor__zona_barrio',   # traversal FK → JOIN automático
            )
            .order_by('fecha')
        )

        if not rows:
            self.stderr.write(self.style.ERROR(
                '    FactOperacionDiaria está vacía. '
                'Ejecuta primero: python manage.py seed_dss'
            ))
            sys.exit(1)

        self.stdout.write(f'    {len(rows):,} registros cargados')
        return rows

    # ─── Paso 2: Construcción de matrices ─────────────────────────────────────

    def _build_matrices(
        self, rows: list[dict]
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """
        X = [nivel_llenado | dia_semana | zona_enc]
        y = toneladas_recogidas
        ids = id_operacion (para el bulk_update posterior)
        """
        self.stdout.write(self.style.HTTP_INFO('\n🔧  Construyendo matrices de features...'))

        ids = np.array([r['id_operacion'] for r in rows], dtype=object)

        X = np.array(
            [
                [
                    float(r['nivel_llenado_inicial_porcentaje']),
                    float(r['fecha'].weekday()),                        # 0=Lun … 6=Dom
                    float(ZONA_ENC.get(r['id_contenedor__zona_barrio'], 0)),
                ]
                for r in rows
            ],
            dtype=np.float32,
        )

        y = np.array(
            [float(r['toneladas_recogidas']) for r in rows],
            dtype=np.float32,
        )

        self.stdout.write(f'    Features   : {" | ".join(FEATURE_NAMES)}')
        self.stdout.write(f'    Shape X    : {X.shape[0]:,} × {X.shape[1]}')
        self.stdout.write(f'    Target y   : toneladas_recogidas  '
                          f'(min={y.min():.2f}, max={y.max():.2f}, μ={y.mean():.2f})')

        # Detalle de codificación de zona para reproducibilidad
        enc_str = '  |  '.join(f'{z}={i}' for z, i in ZONA_ENC.items())
        self.stdout.write(f'    Zona enc.  : {enc_str}')

        return ids, X, y

    # ─── Paso 3: Entrenamiento ────────────────────────────────────────────────

    def _train(
        self, X: np.ndarray, y: np.ndarray
    ) -> tuple['RandomForestRegressor', dict]:
        self.stdout.write(self.style.HTTP_INFO(
            f'\n🌲  Entrenando RandomForestRegressor '
            f'(n_estimators={N_ESTIMATORS}, max_depth={MAX_DEPTH}, '
            f'min_samples_leaf={MIN_SAMPLES}, n_jobs=-1)...'
        ))
        self.stdout.write('    Puede tardar algunos segundos con 182 K registros...')

        X_train, X_test, y_train, y_test = train_test_split(
            X, y,
            test_size=TEST_SIZE,
            random_state=RANDOM_STATE,
            shuffle=True,
        )

        rf = RandomForestRegressor(
            n_estimators=N_ESTIMATORS,
            max_depth=MAX_DEPTH,
            min_samples_leaf=MIN_SAMPLES,
            n_jobs=-1,
            random_state=RANDOM_STATE,
            verbose=0,
        )
        rf.fit(X_train, y_train)

        y_pred_test = rf.predict(X_test)

        metrics = {
            'r2':      float(r2_score(y_test, y_pred_test)),
            'rmse':    float(np.sqrt(mean_squared_error(y_test, y_pred_test))),
            'mae':     float(mean_absolute_error(y_test, y_pred_test)),
            'n_train': len(X_train),
            'n_test':  len(X_test),
        }

        self.stdout.write('    Entrenamiento completado.')
        return rf, metrics

    # ─── Paso 4: Métricas ─────────────────────────────────────────────────────

    def _print_metrics(self, metrics: dict) -> None:
        self.stdout.write(self.style.HTTP_INFO(
            f'\n📏  Métricas en conjunto de prueba ({int(TEST_SIZE * 100)}%):')
        )
        sep = '    ' + '─' * 50

        r2 = metrics['r2']
        r2_color = (
            self.style.SUCCESS if r2 >= 0.85 else
            self.style.WARNING if r2 >= 0.60 else
            self.style.ERROR
        )

        self.stdout.write(sep)
        self.stdout.write(r2_color(
            f"    R²   = {r2:.4f}   "
            f"({'excelente' if r2 >= 0.90 else 'bueno' if r2 >= 0.75 else 'mejorable'})"
        ))
        self.stdout.write(f"    RMSE = {metrics['rmse']:.4f} ton  "
                          f"(error cuadrático medio)")
        self.stdout.write(f"    MAE  = {metrics['mae']:.4f} ton  "
                          f"(error absoluto medio)")
        self.stdout.write(
            f"    Train: {metrics['n_train']:,} registros  │  "
            f"Test: {metrics['n_test']:,} registros"
        )
        self.stdout.write(sep)

    # ─── Paso 5: Importancia de features ──────────────────────────────────────

    def _print_importances(self, rf: 'RandomForestRegressor') -> None:
        self.stdout.write(self.style.HTTP_INFO(
            '\n📈  Importancia de features (Mean Decrease Impurity):'
        ))

        importances = rf.feature_importances_
        pairs = sorted(zip(FEATURE_NAMES, importances), key=lambda t: -t[1])

        sep = '    ' + '─' * 52
        self.stdout.write(sep)

        bar_width = 28
        for name, imp in pairs:
            pct = imp * 100
            filled = int(bar_width * imp)
            bar = '█' * filled + '░' * (bar_width - filled)
            self.stdout.write(f'    {name:<15}  {bar}  {pct:5.1f} %')

        self.stdout.write(sep)

        # Interpretación automática del feature más importante
        top_name, top_imp = pairs[0]
        self.stdout.write(
            f'    → "{top_name}" explica el {top_imp * 100:.1f} % '
            f'de la varianza en toneladas_recogidas.'
        )

    # ─── Paso 6: Persistencia ─────────────────────────────────────────────────

    def _save_predictions(
        self,
        rf: 'RandomForestRegressor',
        ids: np.ndarray,
        X: np.ndarray,
    ) -> None:
        """
        Predice sobre TODO el dataset histórico y persiste con bulk_update.
        Cada batch genera un solo UPDATE … CASE WHEN … sobre BATCH_SIZE filas.
        """
        self.stdout.write(self.style.HTTP_INFO(
            '\n💾  Guardando prediccion_toneladas en FactOperacionDiaria...'
        ))

        preds: np.ndarray = rf.predict(X)

        # Crear instancias mínimas: sólo PK + campo a actualizar
        ops = [
            FactOperacionDiaria(
                id_operacion=pk,
                prediccion_toneladas=Decimal(str(round(max(0.01, float(pred)), 2))),
            )
            for pk, pred in zip(ids, preds)
        ]

        total = len(ops)
        updated = 0
        for start in range(0, total, BATCH_SIZE):
            chunk = ops[start: start + BATCH_SIZE]
            FactOperacionDiaria.objects.bulk_update(chunk, ['prediccion_toneladas'])
            updated += len(chunk)
            self._bar(updated, total, 'bulk_update   ')

        self.stdout.write(f'\n    {total:,} predicciones guardadas')
        self.stdout.write(
            f'    Rango predicho : [{preds.min():.2f} , {preds.max():.2f}] ton'
        )
        self.stdout.write(
            f'    Media predicha : {preds.mean():.2f} ton  '
            f'(real: {X[:, 0].mean() * 0:.2f} ton)'
        )

    # ─── Entry point ──────────────────────────────────────────────────────────

    def handle(self, *args, **options) -> None:
        if not SKLEARN_OK:
            self.stderr.write(self.style.ERROR(
                'scikit-learn no encontrado.\n'
                'Instálalo con:  pip install scikit-learn'
            ))
            sys.exit(1)

        sep = '─' * 62
        self.stdout.write(self.style.SUCCESS(sep))
        self.stdout.write(self.style.SUCCESS(
            '  Random Forest DSS  —  Predicción de Toneladas Recogidas'
        ))
        self.stdout.write(self.style.SUCCESS(
            f'  Features: nivel_llenado  |  dia_semana  |  zona_enc'
        ))
        self.stdout.write(self.style.SUCCESS(
            f'  Target  : toneladas_recogidas'
        ))
        self.stdout.write(self.style.SUCCESS(sep))

        rows             = self._load_data()
        ids, X, y        = self._build_matrices(rows)
        rf, metrics      = self._train(X, y)
        self._print_metrics(metrics)
        self._print_importances(rf)
        self._save_predictions(rf, ids, X)
        # Congelar y guardar el cerebro
        os.makedirs('ml_models', exist_ok=True)
        joblib.dump(rf, 'ml_models/random_forest.pkl')
        self.stdout.write(self.style.SUCCESS('  🧠 Cerebro físico guardado en: ml_models/random_forest.pkl'))

        self.stdout.write(self.style.SUCCESS(f'\n{sep}'))
        self.stdout.write(self.style.SUCCESS('  ✓  Modelo entrenado y predicciones guardadas'))
        self.stdout.write(self.style.SUCCESS(f'{sep}\n'))
