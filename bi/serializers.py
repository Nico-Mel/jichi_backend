import uuid

from django.utils import timezone
from rest_framework import serializers

from bi.models import DimContenedor, DimUsuario, FactAlertaCiudadana

TIPOS_PROBLEMA_CHOICES = [
    'Contenedor lleno',
    'Desbordamiento de basura',
    'Mal olor persistente',
    'Basura en vía pública',
    'Contenedor dañado o volcado',
    'Recolección no realizada',
    'Basura no clasificada',
    'Presencia de animales en área',
]


class DimContenedorSerializer(serializers.ModelSerializer):
    """Datos del contenedor para el mapa del frontend."""

    class Meta:
        model = DimContenedor
        fields = [
            'id_contenedor',
            'zona_barrio',
            'latitud',
            'longitud',
            'cluster_asignado',
            'riesgo_desborde_clasificacion',
        ]


class FactAlertaCiudadanaSerializer(serializers.ModelSerializer):
    """Representación de lectura de una alerta (usado en la respuesta 201)."""

    class Meta:
        model = FactAlertaCiudadana
        fields = [
            'id_alerta',
            'fecha_hora',
            'zona_barrio',
            'tipo_problema',
            'estado',
        ]


class AlertaCreateSerializer(serializers.Serializer):
    """
    Serializador de escritura para que un ciudadano reporte un problema.
    Valida la existencia de DimUsuario y DimContenedor antes de persistir.
    """

    id_usuario = serializers.UUIDField(
        help_text='UUID del ciudadano registrado en DimUsuario.',
    )
    id_contenedor = serializers.UUIDField(
        required=False,
        allow_null=True,
        default=None,
        help_text='UUID del contenedor afectado. Omitir si el reporte es solo zonal.',
    )
    zona_barrio = serializers.CharField(max_length=120)
    tipo_problema = serializers.ChoiceField(choices=TIPOS_PROBLEMA_CHOICES)

    def validate_id_usuario(self, value):
        if not DimUsuario.objects.filter(id_usuario=value).exists():
            raise serializers.ValidationError('Usuario no encontrado en DimUsuario.')
        return value

    def validate_id_contenedor(self, value):
        if value is not None and not DimContenedor.objects.filter(id_contenedor=value).exists():
            raise serializers.ValidationError('Contenedor no encontrado en DimContenedor.')
        return value

    def create(self, validated_data):
        usuario = DimUsuario.objects.get(id_usuario=validated_data['id_usuario'])

        contenedor_uuid = validated_data.get('id_contenedor')
        contenedor = (
            DimContenedor.objects.get(id_contenedor=contenedor_uuid)
            if contenedor_uuid else None
        )

        return FactAlertaCiudadana.objects.create(
            id_alerta=uuid.uuid4(),
            fecha_hora=timezone.now(),
            id_usuario=usuario,
            id_contenedor=contenedor,
            zona_barrio=validated_data['zona_barrio'],
            tipo_problema=validated_data['tipo_problema'],
            estado='Pendiente',
        )


class DashboardKPIsSerializer(serializers.Serializer):
    """Estructura de los KPIs del dashboard principal (solo lectura)."""

    alertas_pendientes    = serializers.IntegerField()
    contenedores_criticos = serializers.IntegerField()
    toneladas_ultimo_mes  = serializers.FloatField()

class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()