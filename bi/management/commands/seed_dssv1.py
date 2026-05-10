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

ZONA_BOUNDS = {
    'Equipetrol':        {'lat': (-17.775, -17.760), 'lon': (-63.205, -63.185)},
    'Plan 3000':         {'lat': (-17.815, -17.790), 'lon': (-63.115, -63.090)},
    'Villa 1ro de Mayo': {'lat': (-17.845, -17.825), 'lon': (-63.175, -63.150)},
    'Zona Norte':        {'lat': (-17.745, -17.720), 'lon': (-63.205, -63.185)},
}

TASA_ALERTAS = {
    'Equipetrol': 3, 'Plan 3000': 6, 'Villa 1ro de Mayo': 3, 'Zona Norte': 3,
}

BATCH_SIZE = 500
CAMIONES_TOTAL = 30
CONTENEDORES_TOTAL = 1000
USUARIOS_TOTAL = 50
DIAS_HISTORIAL = 182 # 6 meses


class Command(BaseCommand):
    help = 'Pobla el DSS simulando 5 meses de caos y 1 mes de mejora con IA'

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
        self.stdout.write(self.style.HTTP_INFO('\n📦  Sembrando contenedores...'))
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
        self.stdout.write(self.style.HTTP_INFO('\n👥  Sembrando usuarios... (Correos fijos)'))
        usuarios = []
        # Administradores: admin01@jichi.bo, admin02...
        for i in range(10):
            usuarios.append(DimUsuario(
                id_usuario=uuid.uuid4(), nombre=f'{random.choice(NOMBRES)} {random.choice(APELLIDOS)}',
                rol='Administrador', email=f'admin{i + 1:02d}@jichi.bo'
            ))
        # Ciudadanos: ciudadano01@jichi.bo, ciudadano02...
        for i in range(40):
            usuarios.append(DimUsuario(
                id_usuario=uuid.uuid4(), nombre=f'{random.choice(NOMBRES)} {random.choice(APELLIDOS)}',
                rol='Ciudadano', email=f'ciudadano{i + 1:02d}@jichi.bo'
            ))
        self._bulk(DimUsuario, usuarios, 'Usuarios      ')
        return usuarios

    def _seed_fact_operacion(self, camiones: list, contenedores: list) -> None:
        self.stdout.write(self.style.HTTP_INFO('\n📊  Sembrando FactOperacionDiaria (500 por día)...'))
        hoy = date.today()
        fechas = [hoy - timedelta(days=DIAS_HISTORIAL - i) for i in range(DIAS_HISTORIAL)]
        total = len(fechas) * 500
        buffer, procesados = [], 0

        for fecha in fechas:
            es_fin_semana = fecha.weekday() in (4, 5, 6)
            es_era_ia = (hoy - fecha).days <= 30 # Últimos 30 días = IA activada
            
            # Solo visitan 500 contenedores al azar por día, no los 1000
            contenedores_del_dia = random.sample(contenedores, 500)

            for contenedor in contenedores_del_dia:
                zona = contenedor.zona_barrio
                camion = random.choice(camiones)

                if zona == 'Equipetrol' and es_fin_semana: nivel = random.randint(85, 100)
                elif zona == 'Equipetrol': nivel = random.randint(35, 72)
                elif zona == 'Plan 3000': nivel = random.randint(60, 95)
                elif zona == 'Villa 1ro de Mayo': nivel = random.randint(30, 78)
                else: nivel = random.randint(20, 65)

                cap = float(camion.capacidad_toneladas)
                toneladas = round(min(cap, max(0.01, cap * (nivel / 100) * random.uniform(0.80, 1.05))), 2)

                # Si estamos en el mes de la IA, el combustible rinde mucho mejor (rutas óptimas)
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
        self.stdout.write(self.style.HTTP_INFO('\n🚨  Sembrando FactAlertaCiudadana...'))
        hoy = date.today()
        fechas = [hoy - timedelta(days=DIAS_HISTORIAL - i) for i in range(DIAS_HISTORIAL)]
        ciudadanos = [u for u in usuarios if u.rol == 'Ciudadano']
        por_zona = {c.zona_barrio: [] for c in contenedores}
        for c in contenedores: por_zona[c.zona_barrio].append(c)

        alertas = []
        for fecha in fechas:
            antiguedad = (hoy - fecha).days
            prob_resuelto = min(0.92, antiguedad / DIAS_HISTORIAL)
            
            # MAGIA PARA LA DEFENSA: Si la fecha es de los últimos 30 días, las alertas caen un 70%
            es_era_ia = antiguedad <= 30
            factor_mejora = 0.3 if es_era_ia else 1.0 

            for zona, tasa in TASA_ALERTAS.items():
                tasa_real = max(1, int(tasa * factor_mejora)) if es_era_ia else tasa
                for _ in range(tasa_real):
                    hora_dt = datetime(fecha.year, fecha.month, fecha.day, random.randint(6, 22), random.randint(0, 59), tzinfo=timezone.utc)
                    alertas.append(FactAlertaCiudadana(
                        id_alerta=uuid.uuid4(), fecha_hora=hora_dt, id_usuario=random.choice(ciudadanos),
                        id_contenedor=random.choice(por_zona[zona]), zona_barrio=zona,
                        tipo_problema=random.choice(TIPOS_PROBLEMA),
                        estado='Resuelto' if random.random() < prob_resuelto else 'Pendiente',
                    ))

        self._bulk(FactAlertaCiudadana, alertas, 'Alertas       ')
        self.stdout.write(f'\n    {len(alertas):,} alertas insertadas (con bajón en el último mes!)')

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