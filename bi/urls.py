from django.urls import path
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from bi.views import (
    AlertaCreateView,
    CleanDBView,
    ContenedoresListView,
    CustomLoginSoloEmailView,
    DashboardKPIsView,
    OperacionesSemanaView,
    ProyeccionFuturaView,
    SeedDBView,
    TriggerMLView,
)

urlpatterns = [
    # Auth
    path('token/',         CustomLoginSoloEmailView.as_view(), name='token_obtain_pair'),
    path('token/refresh/', TokenRefreshView.as_view(),    name='token_refresh'),

    # Recursos
    path('contenedores/', ContenedoresListView.as_view(), name='contenedores_list'),
    path('alertas/',      AlertaCreateView.as_view(),     name='alerta_create'),

    # Dashboard
    path('kpis/',         DashboardKPIsView.as_view(),   name='dashboard_kpis'),

    # ML
    path('run-ml/',       TriggerMLView.as_view(),        name='trigger_ml'),

    # Gráficos
    path('grafico-semana/',    OperacionesSemanaView.as_view(), name='operaciones_semana'),
    path('proyeccion-semana/', ProyeccionFuturaView.as_view(),  name='proyeccion_futura'),

    # Gestión de datos
    path('clean-db/', CleanDBView.as_view(), name='clean_db'),
    path('seed-db/',  SeedDBView.as_view(),  name='seed_db'),
]
