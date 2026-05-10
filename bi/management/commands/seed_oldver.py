import random
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from django.core.management.base import BaseCommand

from bi.models import (
    DimCamion,
    DimContenedor,
    DimUsuario,
    FactAlertaCiudadana,
    FactOperacionDiaria,
)

# ─── Datos de referencia ──────────────────────────────────────────────────────

NOMBRES = [
    'Ana', 'Carlos', 'María', 'José', 'Lucía', 'Pedro', 'Sofía', 'Juan',
    'Valentina', 'Miguel', 'Camila', 'Diego', 'Paula', 'Andrés', 'Fernanda',
    'Luis', 'Natalia', 'Roberto', 'Isabel', 'Ricardo', 'Elena', 'Marcos',
    'Gabriela', 'Sebastián', 'Paola',
]
APELLIDOS = [
    'Mendoza', 'Gutiérrez', 'Flores', 'Vargas', 'Rojas', 'Morales',
    'Jiménez', 'Castro', 'Ramírez', 'Torres', 'Herrera', 'Medina',
    'Delgado', 'Quispe', 'Mamani', 'Condori', 'Vásquez', 'Molina',
    'Pereira', 'Salvatierra', 'Suárez', 'Chávez',
]
TIPOS_PROBLEMA = [
    'Contenedor lleno',
    'Desbordamiento de basura',
    'Mal olor persistente',
    'Basura en vía pública',
    'Contenedor dañado o volcado',
    'Recolección no realizada',
    'Basura no clasificada',
    'Presencia de animales en área',
]

# Coordenadas reales aproximadas de cada zona en Santa Cruz de la Sierra
ZONA_BOUNDS = {
    'Equipetrol':        {'lat': (-17.775, -17.760), 'lon': (-63.205, -63.185)},
    'Plan 3000':         {'lat': (-17.815, -17.790), 'lon': (-63.115, -63.090)},
    'Villa 1ro de Mayo': {'lat': (-17.845, -17.825), 'lon': (-63.175, -63.150)},
    'Zona Norte':        {'lat': (-17.745, -17.720), 'lon': (-63.205, -63.185)},
}

# Alertas diarias por zona — Plan 3000 duplica al resto (patrón BI)
TASA_ALERTAS = {
    'Equipetrol':        3,
    'Plan 3000':         6,
    'Villa 1ro de Mayo': 3,
    'Zona Norte':        3,
}

BATCH_SIZE = 500
CAMIONES_TOTAL = 30
CONTENEDORES_TOTAL = 1000   # 250 por zona
USUARIOS_TOTAL = 50         # 10 Admin + 40 Ciudadano
DIAS_HISTORIAL = 182        # ~6 meses


class Command(BaseCommand):
    help = 'Pobla el DSS con datos realistas de 6 meses para análisis BI y K-Means'

    # ─── Utilidades de progreso ───────────────────────────────────────────────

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

    def _bulk(self, model, objects: list, prefix: str) -> None:
        """Inserta en lotes de BATCH_SIZE mostrando barra de progreso."""
        total = len(objects)
        for start in range(0, total, BATCH_SIZE):
            chunk = objects[start: start + BATCH_SIZE]
            model.objects.bulk_create(chunk)
            self._bar(min(start + BATCH_SIZE, total), total, prefix)

    # ─── Limpieza ─────────────────────────────────────────────────────────────

    def _cleanup(self) -> None:
        self.stdout.write(self.style.WARNING('\n⟳  Limpiando datos existentes...'))
        # Orden FK-safe: primero hechos, luego dimensiones
        pasos = [
            ('FactAlertaCiudadana', FactAlertaCiudadana),
            ('FactOperacionDiaria', FactOperacionDiaria),
            ('DimUsuario',          DimUsuario),
            ('DimContenedor',       DimContenedor),
            ('DimCamion',           DimCamion),
        ]
        for nombre, model in pasos:
            count, _ = model.objects.all().delete()
            self.stdout.write(f'    {nombre:<22} {count:>6} registros eliminados')

    # ─── Dimensiones ──────────────────────────────────────────────────────────

    def _seed_camiones(self) -> list:
        self.stdout.write(self.style.HTTP_INFO('\n🚛  Sembrando camiones...'))
        placas_usadas: set = set()
        camiones = []
        while len(camiones) < CAMIONES_TOTAL:
            placa = f'SCZ-{random.randint(1000, 9999)}{random.choice("ABCDE")}'
            if placa in placas_usadas:
                continue
            placas_usadas.add(placa)
            camiones.append(DimCamion(
                id_camion=uuid.uuid4(),
                placa=placa,
                capacidad_toneladas=Decimal(str(round(random.uniform(5.0, 15.0), 2))),
                estado='activo',
            ))
        self._bulk(DimCamion, camiones, 'Camiones      ')
        self.stdout.write(f'    {len(camiones)} camiones (estado=activo)')
        return camiones

    def _seed_contenedores(self) -> list:
        self.stdout.write(self.style.HTTP_INFO('\n📦  Sembrando contenedores...'))
        per_zona = CONTENEDORES_TOTAL // len(ZONA_BOUNDS)
        contenedores = []
        for zona, bounds in ZONA_BOUNDS.items():
            for _ in range(per_zona):
                lat = round(random.uniform(*bounds['lat']), 6)
                lon = round(random.uniform(*bounds['lon']), 6)
                contenedores.append(DimContenedor(
                    id_contenedor=uuid.uuid4(),
                    zona_barrio=zona,
                    latitud=Decimal(str(lat)),
                    longitud=Decimal(str(lon)),
                ))
        self._bulk(DimContenedor, contenedores, 'Contenedores  ')
        self.stdout.write(f'    {len(contenedores)} contenedores ({per_zona}/zona)')
        return contenedores

    def _seed_usuarios(self) -> list:
        self.stdout.write(self.style.HTTP_INFO('\n👥  Sembrando usuarios...'))
        roles = ['Administrador'] * 10 + ['Ciudadano'] * 40
        random.shuffle(roles)
        usuarios = []
        for i, rol in enumerate(roles):
            nombre = f'{random.choice(NOMBRES)} {random.choice(APELLIDOS)}'
            usuarios.append(DimUsuario(
                id_usuario=uuid.uuid4(),
                nombre=nombre,
                rol=rol,
                email=f'usuario{i + 1:03d}@jichi.bo',
            ))
        self._bulk(DimUsuario, usuarios, 'Usuarios      ')
        self.stdout.write('    50 usuarios (10 Administrador / 40 Ciudadano)')
        return usuarios

    # ─── Hechos ───────────────────────────────────────────────────────────────

    def _seed_fact_operacion(self, camiones: list, contenedores: list) -> None:
        self.stdout.write(self.style.HTTP_INFO('\n📊  Sembrando FactOperacionDiaria...'))
        self.stdout.write(
            f'    Generando {DIAS_HISTORIAL} días × {len(contenedores):,} contenedores '
            f'= {DIAS_HISTORIAL * len(contenedores):,} registros...'
        )

        hoy = date.today()
        fechas = [hoy - timedelta(days=DIAS_HISTORIAL - i) for i in range(DIAS_HISTORIAL)]

        total = len(fechas) * len(contenedores)
        buffer: list = []
        procesados = 0

        for fecha in fechas:
            # weekday(): 0=Lun … 4=Vie, 5=Sáb, 6=Dom
            es_fin_semana = fecha.weekday() in (4, 5, 6)

            for contenedor in contenedores:
                zona = contenedor.zona_barrio
                camion = random.choice(camiones)

                # ── Nivel de llenado (patrón clave para K-Means) ──────────
                if zona == 'Equipetrol' and es_fin_semana:
                    nivel = random.randint(85, 100)   # patrón fin de semana
                elif zona == 'Equipetrol':
                    nivel = random.randint(35, 72)
                elif zona == 'Plan 3000':
                    nivel = random.randint(60, 95)    # alta densidad poblacional
                elif zona == 'Villa 1ro de Mayo':
                    nivel = random.randint(30, 78)
                else:                                 # Zona Norte
                    nivel = random.randint(20, 65)

                # ── Toneladas proporcionales al nivel de llenado ──────────
                cap = float(camion.capacidad_toneladas)
                toneladas = round(
                    min(cap, max(0.01, cap * (nivel / 100) * random.uniform(0.80, 1.05))),
                    2,
                )

                # ── Combustible proporcional a toneladas + ruido ──────────
                # Modelo: litros = ruta_base + toneladas * eficiencia + ruido
                litros_base = random.uniform(18, 35) + toneladas * random.uniform(11.5, 18.5)
                litros = round(max(0.5, litros_base * random.uniform(0.92, 1.08)), 2)

                buffer.append(FactOperacionDiaria(
                    id_operacion=uuid.uuid4(),
                    fecha=fecha,
                    id_camion=camion,
                    id_contenedor=contenedor,
                    toneladas_recogidas=Decimal(str(toneladas)),
                    litros_combustible=Decimal(str(litros)),
                    nivel_llenado_inicial_porcentaje=nivel,
                    ruta_completada=random.random() > 0.05,  # 95% rutas completadas
                ))
                procesados += 1

                if len(buffer) >= BATCH_SIZE:
                    FactOperacionDiaria.objects.bulk_create(buffer)
                    buffer.clear()
                    self._bar(procesados, total, 'Operaciones   ')

        if buffer:
            FactOperacionDiaria.objects.bulk_create(buffer)

        self._bar(total, total, 'Operaciones   ')
        self.stdout.write(f'\n    {total:,} operaciones insertadas')

    def _seed_fact_alertas(self, usuarios: list, contenedores: list) -> None:
        self.stdout.write(self.style.HTTP_INFO('\n🚨  Sembrando FactAlertaCiudadana...'))

        hoy = date.today()
        fechas = [hoy - timedelta(days=DIAS_HISTORIAL - i) for i in range(DIAS_HISTORIAL)]
        ciudadanos = [u for u in usuarios if u.rol == 'Ciudadano']

        # Índice zona → contenedores para asignación rápida
        por_zona: dict = {}
        for c in contenedores:
            por_zona.setdefault(c.zona_barrio, []).append(c)

        alertas: list = []
        for fecha in fechas:
            # Alertas más antiguas → mayor probabilidad de estar resueltas
            antiguedad = (hoy - fecha).days
            prob_resuelto = min(0.92, antiguedad / DIAS_HISTORIAL)

            for zona, tasa in TASA_ALERTAS.items():
                for _ in range(tasa):
                    hora_dt = datetime(
                        fecha.year, fecha.month, fecha.day,
                        random.randint(6, 22), random.randint(0, 59),
                        tzinfo=timezone.utc,
                    )
                    alertas.append(FactAlertaCiudadana(
                        id_alerta=uuid.uuid4(),
                        fecha_hora=hora_dt,
                        id_usuario=random.choice(ciudadanos),
                        id_contenedor=random.choice(por_zona[zona]),
                        zona_barrio=zona,
                        tipo_problema=random.choice(TIPOS_PROBLEMA),
                        estado='Resuelto' if random.random() < prob_resuelto else 'Pendiente',
                    ))

        total = len(alertas)
        self.stdout.write(
            f'    Plan 3000 tendrá {TASA_ALERTAS["Plan 3000"] * DIAS_HISTORIAL:,} alertas '
            f'vs {TASA_ALERTAS["Equipetrol"] * DIAS_HISTORIAL:,} en otras zonas'
        )
        self._bulk(FactAlertaCiudadana, alertas, 'Alertas       ')
        self.stdout.write(f'\n    {total:,} alertas insertadas')

    # ─── Entry point ──────────────────────────────────────────────────────────

    def handle(self, *args, **options) -> None:
        separador = '─' * 60
        self.stdout.write(self.style.SUCCESS(separador))
        self.stdout.write(self.style.SUCCESS('  DSS Seeder  —  Jichi Backend'))
        self.stdout.write(self.style.SUCCESS(f'  {CAMIONES_TOTAL} camiones · {CONTENEDORES_TOTAL} contenedores · '
                                             f'{USUARIOS_TOTAL} usuarios · {DIAS_HISTORIAL} días'))
        self.stdout.write(self.style.SUCCESS(separador))

        self._cleanup()
        camiones = self._seed_camiones()
        contenedores = self._seed_contenedores()
        usuarios = self._seed_usuarios()
        self._seed_fact_operacion(camiones, contenedores)
        self._seed_fact_alertas(usuarios, contenedores)

        self.stdout.write(self.style.SUCCESS(f'\n{separador}'))
        self.stdout.write(self.style.SUCCESS('  ✓  Seed completado exitosamente'))
        self.stdout.write(self.style.SUCCESS(separador + '\n'))
