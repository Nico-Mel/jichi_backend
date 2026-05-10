# This is an auto-generated Django model module.
# You'll have to do the following manually to clean this up:
#   * Rearrange models' order
#   * Make sure each model has one field with primary_key=True
#   * Make sure each ForeignKey and OneToOneField has `on_delete` set to the desired behavior
#   * Remove `managed = False` lines if you wish to allow Django to create, modify, and delete the table
# Feel free to rename the models, but don't rename db_table values or field names.
from django.db import models


class DimCamion(models.Model):
    id_camion = models.UUIDField(primary_key=True)
    placa = models.CharField(max_length=20, db_comment='Matricula del vehiculo')
    capacidad_toneladas = models.DecimalField(max_digits=6, decimal_places=2, db_comment='Capacidad maxima en toneladas metricas')
    estado = models.CharField(max_length=10, db_comment='activo | inactivo')

    class Meta:
        managed = False
        db_table = 'dim_camion'
        db_table_comment = 'Flota de camiones recolectores'


class DimContenedor(models.Model):
    id_contenedor = models.UUIDField(primary_key=True)
    zona_barrio = models.CharField(max_length=120, db_comment='Barrio o zona donde esta el contenedor')
    latitud = models.DecimalField(max_digits=9, decimal_places=6, db_comment='Latitud decimal WGS-84')
    longitud = models.DecimalField(max_digits=9, decimal_places=6, db_comment='Longitud decimal WGS-84')
    cluster_asignado = models.CharField(max_length=50, blank=True, null=True)
    riesgo_desborde_clasificacion = models.CharField(max_length=10, blank=True, null=True)

    class Meta:
        managed = False
        db_table = 'dim_contenedor'
        db_table_comment = 'Puntos de acopio/contenedores urbanos'


class DimUsuario(models.Model):
    id_usuario = models.UUIDField(primary_key=True)
    nombre = models.CharField(max_length=150)
    rol = models.CharField(max_length=20, db_comment='Administrador | Ciudadano')
    email = models.CharField(unique=True, max_length=254, db_comment='Correo electronico unico')

    class Meta:
        managed = False
        db_table = 'dim_usuario'
        db_table_comment = 'Usuarios del sistema: ciudadanos y administradores'


class FactAlertaCiudadana(models.Model):
    id_alerta = models.UUIDField(primary_key=True)
    fecha_hora = models.DateTimeField()
    id_usuario = models.ForeignKey(DimUsuario, models.DO_NOTHING, db_column='id_usuario')
    id_contenedor = models.ForeignKey(DimContenedor, models.DO_NOTHING, db_column='id_contenedor', blank=True, null=True, db_comment='NULL cuando el reporte es solo zonal')
    zona_barrio = models.CharField(max_length=120)
    tipo_problema = models.CharField(max_length=100)
    estado = models.CharField(max_length=15, db_comment='Pendiente | Resuelto')

    class Meta:
        managed = False
        db_table = 'fact_alerta_ciudadana'
        db_table_comment = 'Alertas y reportes ciudadanos sobre residuos'


class FactOperacionDiaria(models.Model):
    id_operacion = models.UUIDField(primary_key=True)
    fecha = models.DateField()
    id_camion = models.ForeignKey(DimCamion, models.DO_NOTHING, db_column='id_camion')
    id_contenedor = models.ForeignKey(DimContenedor, models.DO_NOTHING, db_column='id_contenedor')
    toneladas_recogidas = models.DecimalField(max_digits=6, decimal_places=2, db_comment='Peso total recolectado en toneladas metricas')
    litros_combustible = models.DecimalField(max_digits=8, decimal_places=2)
    nivel_llenado_inicial_porcentaje = models.IntegerField(db_comment='Llenado del contenedor antes de la recoleccion (0-100)')
    ruta_completada = models.BooleanField(db_comment='TRUE = ruta completada / FALSE = parcial')
    prediccion_toneladas = models.DecimalField(max_digits=6, decimal_places=2, blank=True, null=True)

    class Meta:
        managed = False
        db_table = 'fact_operacion_diaria'
        db_table_comment = 'Operaciones diarias de recoleccion de residuos'

# ==========================================
# VISTAS ANALÍTICAS (Solo lectura)
# ==========================================

class ResumenOperacionMensualView(models.Model):
    # Asignamos primary_key por requisito de Django (no afecta tu BD)
    zona_barrio = models.CharField(max_length=150, primary_key=True) 
    mes = models.DateTimeField()
    total_operaciones = models.IntegerField()
    toneladas_totales = models.DecimalField(max_digits=10, decimal_places=2, null=True)
    litros_totales = models.DecimalField(max_digits=10, decimal_places=2, null=True)
    nivel_llenado_promedio = models.IntegerField(null=True)
    rutas_completas = models.IntegerField(null=True)

    class Meta:
        managed = False  # Evita que Django intente hacer migraciones sobre esta vista
        db_table = 'v_resumen_operacion_mensual'


class AlertasPendientesView(models.Model):
    # Asignamos primary_key por requisito de Django
    zona_barrio = models.CharField(max_length=150, primary_key=True)
    tipo_problema = models.CharField(max_length=100)
    total_alertas = models.IntegerField()
    alerta_mas_antigua = models.DateTimeField(null=True)
    alerta_mas_reciente = models.DateTimeField(null=True)

    class Meta:
        managed = False
        db_table = 'v_alertas_pendientes'


class EficienciaCamionView(models.Model):
    # La placa es un excelente identificador único
    placa = models.CharField(max_length=50, primary_key=True)
    capacidad_toneladas = models.DecimalField(max_digits=10, decimal_places=2)
    estado = models.CharField(max_length=50)
    operaciones_realizadas = models.IntegerField()
    toneladas_acumuladas = models.DecimalField(max_digits=10, decimal_places=2, null=True)
    litros_acumulados = models.DecimalField(max_digits=10, decimal_places=2, null=True)
    toneladas_por_litro = models.DecimalField(max_digits=10, decimal_places=4, null=True)

    class Meta:
        managed = False
        db_table = 'v_eficiencia_camion'