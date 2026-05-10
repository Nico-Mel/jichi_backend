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
    'Contenedor lleno', 'Desbordamiento de basura', 'Mal olor persistente',
    'Basura en vía pública', 'Contenedor dañado o volcado', 
    'Recolección no realizada', 'Basura no clasificada', 'Presencia de animales en área',
]

# ¡10 Zonas reales de Santa Cruz!
ZONA_BOUNDS = {
    'Centro (Casco Viejo)': {'lat': (-17.795, -17.775), 'lon': (-63.190, -63.170)},
    'Equipetrol':           {'lat': (-17.775, -17.760), 'lon': (-63.205, -63.185)},
    'Urubó':                {'lat': (-17.760, -17.730), 'lon': (-63.235, -63.210)},
    'Zona Norte (Banzer)':  {'lat': (-17.745, -17.720), 'lon': (-63.205, -63.185)},
    'Villa 1ro de Mayo':    {'lat': (-17.845, -17.800), 'lon': (-63.150, -63.120)},
    'Plan 3000':            {'lat': (-17.815, -17.780), 'lon': (-63.115, -63.080)},
    'Doble Vía La Guardia': {'lat': (-17.830, -17.800), 'lon': (-63.220, -63.190)},
    'Pampa de la Isla':     {'lat': (-17.760, -17.730), 'lon': (-63.150, -63.120)},
    'Los Lotes':            {'lat': (-17.860, -17.830), 'lon': (-63.190, -63.160)},
    'Av. Santos Dumont':    {'lat': (-17.825, -17.800), 'lon': (-63.190, -63.170)},
}

# Probabilidad de que ocurra una alerta diaria por zona (mucho más realista)
# Valores más altos = Zonas Críticas
PROB_ALERTA_DIARIA = {
    'Centro (Casco Viejo)': 0.4, 'Equipetrol': 0.2, 'Urubó': 0.1, 'Zona Norte (Banzer)': 0.3,
    'Villa 1ro de Mayo': 0.7, 'Plan 3000': 0.8, 'Doble Vía La Guardia': 0.5, 
    'Pampa de la Isla': 0.6, 'Los Lotes': 0.7, 'Av. Santos Dumont': 0.4,
}

BATCH_SIZE = 500
CAMIONES_TOTAL = 30
CONTENEDORES_TOTAL = 1000
USUARIOS_TOTAL = 50
DIAS_HISTORIAL = 365 # ¡Ampliamos a 1 año para tener mejor historial!


class Command(BaseCommand):
    help = 'Pobla el DSS simulando 11 meses de caos y 1 mes de mejora con IA'

    def _bar(self, current: int, total: int, prefix: str = '', width: int = 45) -> None:
        pct = current / total if total else 1.0
        filled = int(width * pct)
        bar = '█' * filled + '░' * (width - filled)
        self.stdout.write(f'\r    {prefix} |{bar}| {pct:5.1%} ({current:,}/{total:,})', ending='')
        self.stdout.flush()
        if current >= total: self.stdout.write('')

    def _bulk(self, model, objects: list, prefix: str) -> None:
        total = len(objects)
        for start in range(0, total, BATCH_SIZE):
            chunk = objects[start: start + BATCH_SIZE]
            model.objects.bulk_create(chunk)
            self._bar(min(start + BATCH_SIZE, total), total, prefix)

    def _cleanup(self) -> None:
        self.stdout.write(self.style.WARNING('\n⟳  Limpiando datos existentes...'))
        pasos = [
            ('FactAlertaCiudadana', FactAlertaCiudadana), ('FactOperacionDiaria', FactOperacionDiaria),
            ('DimUsuario', DimUsuario), ('DimContenedor', DimContenedor), ('DimCamion', DimCamion),
        ]
        for nombre, model in pasos:
            count, _ = model.objects.all().delete()
            self.stdout.write(f'    {nombre:<22} {count:>6} registros eliminados')

    def _seed_camiones(self) -> list:
        self.stdout.write(self.style.HTTP_INFO('\n🚛  Sembrando camiones...'))
        placas_usadas, camiones = set(), []
        while len(camiones) < CAMIONES_TOTAL:
            placa = f'SCZ-{random.randint(1000, 9999)}{random.choice("ABCDE")}'
            if placa in placas_usadas: continue
            placas_usadas.add(placa)
            camiones.append(DimCamion(
                id_camion=uuid.uuid4(), placa=placa,
                capacidad_toneladas=Decimal(str(round(random.uniform(5.0, 15.0), 2))), estado='activo',
            ))
        self._bulk(DimCamion, camiones, 'Camiones      ')
        return camiones

    def _seed_contenedores(self) -> list:
        self.stdout.write(self.style.HTTP_INFO('\n📦  Sembrando contenedores en 10 zonas...'))
        per_zona = CONTENEDORES_TOTAL // len(ZONA_BOUNDS)
        contenedores = []
        for zona, bounds in ZONA_BOUNDS.items():
            for _ in range(per_zona):
                lat = round(random.uniform(*bounds['lat']), 6)
                lon = round(random.uniform(*bounds['lon']), 6)
                contenedores.append(DimContenedor(
                    id_contenedor=uuid.uuid4(), zona_barrio=zona,
                    latitud=Decimal(str(lat)), longitud=Decimal(str(lon)),
                ))
        self._bulk(DimContenedor, contenedores, 'Contenedores  ')
        return contenedores

    def _seed_usuarios(self) -> list:
        self.stdout.write(self.style.HTTP_INFO('\n👥  Sembrando usuarios (Líderes vecinales)...'))
        usuarios = []
        for i in range(10):
            usuarios.append(DimUsuario(
                id_usuario=uuid.uuid4(), nombre=f'{random.choice(NOMBRES)} {random.choice(APELLIDOS)}',
                rol='Administrador', email=f'admin{i + 1:02d}@jichi.bo'
            ))
        for i in range(40):
            usuarios.append(DimUsuario(
                id_usuario=uuid.uuid4(), nombre=f'{random.choice(NOMBRES)} {random.choice(APELLIDOS)}',
                rol='Ciudadano', email=f'ciudadano{i + 1:02d}@jichi.bo'
            ))
        self._bulk(DimUsuario, usuarios, 'Usuarios      ')
        return usuarios

    def _seed_fact_operacion(self, camiones: list, contenedores: list) -> None:
        self.stdout.write(self.style.HTTP_INFO(f'\n📊  Sembrando Operaciones Diarias ({DIAS_HISTORIAL} días)...'))
        hoy = date.today()
        fechas = [hoy - timedelta(days=DIAS_HISTORIAL - i) for i in range(DIAS_HISTORIAL)]
        total = len(fechas) * 500
        buffer, procesados = [], 0

        for fecha in fechas:
            es_fin_semana = fecha.weekday() in (4, 5, 6)
            es_era_ia = (hoy - fecha).days <= 30
            contenedores_del_dia = random.sample(contenedores, 500)

            for contenedor in contenedores_del_dia:
                zona = contenedor.zona_barrio
                camion = random.choice(camiones)

                # Lógica realista de niveles de basura según la zona
                if zona in ['Plan 3000', 'Villa 1ro de Mayo', 'Los Lotes', 'Pampa de la Isla']:
                    nivel = random.randint(70, 100) # Zonas muy populosas, siempre llenas
                elif zona in ['Equipetrol', 'Urubó', 'Centro (Casco Viejo)'] and es_fin_semana: 
                    nivel = random.randint(80, 100) # Se llenan más los findes (restaurantes/ocio)
                elif zona in ['Centro (Casco Viejo)', 'Equipetrol', 'Zona Norte (Banzer)']:
                    nivel = random.randint(40, 75)
                else: 
                    nivel = random.randint(30, 85)

                cap = float(camion.capacidad_toneladas)
                toneladas = round(min(cap, max(0.01, cap * (nivel / 100) * random.uniform(0.80, 1.05))), 2)

                multiplicador_combustible = 0.55 if es_era_ia else 1.0 
                litros_base = random.uniform(18, 35) + toneladas * random.uniform(11.5, 18.5)
                litros = round(max(0.5, litros_base * random.uniform(0.92, 1.08) * multiplicador_combustible), 2)

                buffer.append(FactOperacionDiaria(
                    id_operacion=uuid.uuid4(), fecha=fecha, id_camion=camion, id_contenedor=contenedor,
                    toneladas_recogidas=Decimal(str(toneladas)), litros_combustible=Decimal(str(litros)),
                    nivel_llenado_inicial_porcentaje=nivel, ruta_completada=random.random() > 0.05,
                ))
                procesados += 1
                if len(buffer) >= BATCH_SIZE:
                    FactOperacionDiaria.objects.bulk_create(buffer)
                    buffer.clear()
                    self._bar(procesados, total, 'Operaciones   ')

        if buffer: FactOperacionDiaria.objects.bulk_create(buffer)
        self._bar(total, total, 'Operaciones   ')

    def _seed_fact_alertas(self, usuarios: list, contenedores: list) -> None:
        self.stdout.write(self.style.HTTP_INFO('\n🚨  Sembrando Alertas Ciudadanas realistas...'))
        hoy = date.today()
        fechas = [hoy - timedelta(days=DIAS_HISTORIAL - i) for i in range(DIAS_HISTORIAL)]
        ciudadanos = [u for u in usuarios if u.rol == 'Ciudadano']
        por_zona = {c.zona_barrio: [] for c in contenedores}
        for c in contenedores: por_zona[c.zona_barrio].append(c)

        alertas = []
        for fecha in fechas:
            antiguedad = (hoy - fecha).days
            prob_resuelto = min(0.95, antiguedad / DIAS_HISTORIAL)
            
            es_era_ia = antiguedad <= 30
            factor_mejora = 0.2 if es_era_ia else 1.0 

            for zona, prob_base in PROB_ALERTA_DIARIA.items():
                # Calcula la probabilidad final de que haya una alerta en esa zona hoy
                prob_real = prob_base * factor_mejora
                
                # A veces hay más de 1 alerta si la probabilidad es alta
                cantidad_alertas = 0
                while random.random() < prob_real:
                    cantidad_alertas += 1
                    prob_real -= 0.5 # Disminuye la chance de múltiples alertas el mismo día

                for _ in range(cantidad_alertas):
                    hora_dt = datetime(fecha.year, fecha.month, fecha.day, random.randint(6, 22), random.randint(0, 59), tzinfo=timezone.utc)
                    alertas.append(FactAlertaCiudadana(
                        id_alerta=uuid.uuid4(), fecha_hora=hora_dt, id_usuario=random.choice(ciudadanos),
                        id_contenedor=random.choice(por_zona[zona]), zona_barrio=zona,
                        tipo_problema=random.choice(TIPOS_PROBLEMA),
                        estado='Resuelto' if random.random() < prob_resuelto else 'Pendiente',
                    ))

        self._bulk(FactAlertaCiudadana, alertas, 'Alertas       ')
        self.stdout.write(f'\n    {len(alertas):,} alertas insertadas (con bajón drástico en el último mes!)')

    def handle(self, *args, **options) -> None:
        separador = '─' * 60
        self.stdout.write(self.style.SUCCESS(separador))
        self.stdout.write(self.style.SUCCESS('  DSS Seeder  —  Jichi Backend'))
        self.stdout.write(self.style.SUCCESS(separador))
        self._cleanup()
        camiones = self._seed_camiones()
        contenedores = self._seed_contenedores()
        usuarios = self._seed_usuarios()
        self._seed_fact_operacion(camiones, contenedores)
        self._seed_fact_alertas(usuarios, contenedores)
        self.stdout.write(self.style.SUCCESS(f'\n{separador}\n  ✓  Seed completado exitosamente\n{separador}\n'))