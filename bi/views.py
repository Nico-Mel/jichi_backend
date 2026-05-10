from datetime import date, timedelta
from io import StringIO
from django.core.management import call_command
from django.db.models import Sum
from django.db.models.functions import TruncDate
from django.db import transaction
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.generics import ListAPIView, CreateAPIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework.generics import GenericAPIView

from bi.models import DimContenedor, FactAlertaCiudadana, FactOperacionDiaria, DimUsuario, DimCamion
from bi.serializers import (
    DimContenedorSerializer, 
    AlertaCreateSerializer, 
    FactAlertaCiudadanaSerializer,
    DashboardKPIsSerializer,
    LoginSerializer
)

class CustomLoginSoloEmailView(GenericAPIView): # <-- Cambiamos APIView por GenericAPIView
    """
    Login simplificado para el prototipo.
    Solo pide el email y genera un token JWT si existe en DimUsuario.
    """
    permission_classes = [AllowAny]
    serializer_class = LoginSerializer # <-- ¡ESTA ES LA MAGIA PARA SWAGGER!

    def post(self, request, *args, **kwargs):
        # Usamos el serializer para que valide el dato (es una buena práctica)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        
        # Sacamos el email ya validadito
        email_recibido = serializer.validated_data['email']
        
        try:
                    usuario = DimUsuario.objects.get(email=email_recibido)
                    
                    # Borramos el RefreshToken.for_user(usuario) y lo armamos a mano:
                    refresh = RefreshToken.for_user(usuario)
                    refresh['user_id'] = str(usuario.id_usuario)
                    refresh['email'] = usuario.email
                    refresh['rol'] = usuario.rol
                    
                    return Response({
                        'access': str(refresh.access_token),
                        'nombre': usuario.nombre,
                        'rol': usuario.rol,
                        'user_id': usuario.id_usuario
                    }, status=status.HTTP_200_OK)
        
        except DimUsuario.DoesNotExist:
            return Response({"error": "Correo no encontrado"}, status=status.HTTP_404_NOT_FOUND)
        
class ContenedoresListView(ListAPIView):
    """
    Cambiado a AllowAny para que no te bloquee el mapa mientras pruebas el front.
    """
    serializer_class = DimContenedorSerializer
    permission_classes = [AllowAny] 
    pagination_class = None
    queryset = DimContenedor.objects.all().order_by('zona_barrio')

class ResetDatabaseView(APIView):
    """
    EL BOTÓN DE PÁNICO: Borra todo y vuelve a ejecutar el seeder.
    POST /api/reset-db/
    """
    permission_classes = [AllowAny] # Libre para que lo uses rápido

    def post(self, request):
        buf = StringIO()
        try:
            with transaction.atomic():
                # Borramos en orden para no romper las FK
                FactAlertaCiudadana.objects.all().delete()
                FactOperacionDiaria.objects.all().delete()
                DimUsuario.objects.all().delete()
                DimContenedor.objects.all().delete()
                DimCamion.objects.all().delete()
                
                # Volvemos a sembrar
                call_command('seed_dss', stdout=buf)
                
            return Response({
                "status": "success",
                "message": "Base de datos reseteada y sembrada con éxito.",
                "output": buf.getvalue()
            })
        except Exception as e:
            return Response({"status": "error", "detail": str(e)}, status=500)

class DashboardKPIsView(APIView):
    """
    GET /api/kpis/
    Retorna el resumen de alto nivel, integrando los 3 modelos de IA.
    """
    permission_classes = [AllowAny]

    def get(self, _):
        hoy = date.today()
        inicio_mes = hoy.replace(day=1)

        # 1. Operativo Básico
        alertas_pendientes = FactAlertaCiudadana.objects.filter(estado='Pendiente').count()
        toneladas_mes = FactOperacionDiaria.objects.filter(fecha__gte=inicio_mes).aggregate(total=Sum('toneladas_recogidas'))['total'] or 0

        # 2. Data Mining (K-Means)
        contenedores_criticos = DimContenedor.objects.filter(cluster_asignado='Crítico').count()

        # 3. Clasificación (Árbol de Decisión)
        # Asumiendo que el modelo guardó 'Riesgo Alto' o algo similar en la clasificación
        contenedores_riesgo_inminente = DimContenedor.objects.exclude(
            riesgo_desborde_clasificacion__isnull=True
        ).exclude(riesgo_desborde_clasificacion='Riesgo Bajo').count()

        # 4. Predicción Continua (Random Forest)
        # Cuántas toneladas predice el algoritmo en total
        prediccion_toneladas = FactOperacionDiaria.objects.aggregate(
            total_predicho=Sum('prediccion_toneladas')
        )['total_predicho'] or 0

        data = {
            'operativo_alertas_pendientes': alertas_pendientes,
            'operativo_toneladas_mes_actual': float(toneladas_mes),
            'ml_kmeans_contenedores_criticos': contenedores_criticos,
            'ml_arbol_riesgo_inminente': contenedores_riesgo_inminente,
            'ml_random_forest_prediccion_toneladas': float(prediccion_toneladas),
        }
        return Response(data)

class TriggerMLView(APIView):
    permission_classes = [AllowAny] # Libre para la defensa

    def post(self, _):
        buf = StringIO()
        try:
            call_command('ml_kmeans', stdout=buf)
            call_command('ml_clasificacion', stdout=buf)
            return Response({
                'status': 'success',
                'output': buf.getvalue()
            })
        except Exception as e:
            return Response({'status': 'error', 'detail': str(e)}, status=500)
        
class AlertaCreateView(CreateAPIView):
    """
    POST /api/alertas/
    Endpoint público: cualquier ciudadano puede reportar un problema.
    """
    serializer_class   = AlertaCreateSerializer
    permission_classes = [AllowAny]

    def create(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        alerta = serializer.save()
        return Response(
            FactAlertaCiudadanaSerializer(alerta).data,
            status=status.HTTP_201_CREATED,
        )


class OperacionesSemanaView(APIView):
    """
    GET /api/grafico-semana/
    Devuelve la suma de toneladas_recogidas agrupada por día
    para los últimos 7 días (incluyendo hoy).
    """

    permission_classes = [AllowAny]

    def get(self, _):
        hoy        = date.today()
        hace_7dias = hoy - timedelta(days=6)

        resultados = (
            FactOperacionDiaria.objects
            .filter(fecha__gte=hace_7dias, fecha__lte=hoy)
            .annotate(dia=TruncDate('fecha'))
            .values('dia')
            .annotate(total_toneladas=Sum('toneladas_recogidas'))
            .order_by('dia')
        )

        data = [
            {
                'fecha':           str(r['dia']),
                'total_toneladas': float(r['total_toneladas']),
            }
            for r in resultados
        ]

        return Response(data)


class ProyeccionFuturaView(APIView):
    """
    GET /api/proyeccion-semana/
    Proyecta las toneladas diarias esperadas para los próximos 7 días.

    Metodología:
      1. Calcula el total de toneladas por día de los últimos 30 días.
      2. Agrupa esos totales por día de semana (0=Lun … 6=Dom) y promedia.
      3. Asigna a cada fecha futura (mañana + 6 días) el promedio de su weekday.
    """

    permission_classes = [AllowAny]

    def get(self, _):
        hoy    = date.today()
        cutoff = hoy - timedelta(days=29)  # ventana 30 días inclusive

        # ── Paso 1: total de toneladas por fecha (1 query SQL) ────────────────
        totales_diarios = (
            FactOperacionDiaria.objects
            .filter(fecha__gte=cutoff, fecha__lte=hoy)
            .values('fecha')
            .annotate(total_dia=Sum('toneladas_recogidas'))
        )

        # ── Paso 2: agrupar totales por día de semana y promediar ─────────────
        # weekday() → 0=Lunes … 6=Domingo  (convención Python / ISO 8601)
        buckets: dict[int, list[float]] = {}
        for fila in totales_diarios:
            wd = fila['fecha'].weekday()
            buckets.setdefault(wd, []).append(float(fila['total_dia']))

        promedios: dict[int, float] = {
            wd: sum(vals) / len(vals)
            for wd, vals in buckets.items()
        }

        # ── Paso 3: proyectar los próximos 7 días empezando mañana ───────────
        data = []
        for delta in range(1, 8):
            fecha_futura = hoy + timedelta(days=delta)
            proyeccion   = promedios.get(fecha_futura.weekday(), 0.0)
            data.append({
                'fecha':                 str(fecha_futura),
                'toneladas_proyectadas': round(proyeccion, 2),
            })

        return Response(data)


class CleanDBView(APIView):
    """
    POST /api/clean-db/
    Borra todos los datos respetando el orden de Foreign Keys:
      1. FactAlertaCiudadana  (referencia DimUsuario y DimContenedor)
      2. FactOperacionDiaria  (referencia DimCamion y DimContenedor)
      3. DimUsuario
      4. DimContenedor
      5. DimCamion
    Envuelto en transaction.atomic() para garantizar consistencia.
    """

    permission_classes = [AllowAny]

    def post(self, _):
        conteos = {}
        try:
            with transaction.atomic():
                conteos['fact_alerta_ciudadana']  = FactAlertaCiudadana.objects.all().delete()[0]
                conteos['fact_operacion_diaria']  = FactOperacionDiaria.objects.all().delete()[0]
                conteos['dim_usuario']            = DimUsuario.objects.all().delete()[0]
                conteos['dim_contenedor']         = DimContenedor.objects.all().delete()[0]
                conteos['dim_camion']             = DimCamion.objects.all().delete()[0]
        except Exception as exc:
            return Response(
                {'status': 'error', 'detail': str(exc)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response({
            'status':  'success',
            'message': 'Base de datos limpiada correctamente.',
            'deleted': conteos,
        })


class SeedDBView(APIView):
    """
    POST /api/seed-db/
    Ejecuta el comando seed_dss y devuelve su salida de consola.
    Requiere que las tablas estén vacías (usar /api/clean-db/ primero si es necesario).
    """

    permission_classes = [AllowAny]

    def post(self, _):
        buf = StringIO()
        try:
            call_command('seed_dss', stdout=buf, stderr=buf)
        except Exception as exc:
            return Response(
                {'status': 'error', 'detail': str(exc)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response({
            'status':  'success',
            'message': 'Base de datos sembrada correctamente.',
            'output':  buf.getvalue(),
        })