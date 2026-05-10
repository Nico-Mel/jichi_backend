# jichi_backend
# 🦎 Jichi Backend: DSS & Machine Learning API

![Python](https://img.shields.io/badge/Python-3.10+-blue?logo=python&logoColor=white)
![Django](https://img.shields.io/badge/Django-REST_Framework-092E20?logo=django&logoColor=white)
![Machine Learning](https://img.shields.io/badge/Machine_Learning-Scikit_Learn-F7931E?logo=scikit-learn&logoColor=white)

Backend y motor de Inteligencia Artificial para **Jichi**, un Sistema de Soporte a Decisiones (DSS) orientado a la optimización de la gestión de residuos sólidos en Santa Cruz de la Sierra. Construido bajo una arquitectura de Data Warehouse, este proyecto integra simulación IoT y modelos predictivos.

## 🚀 Arquitectura y Características Core

* **Data Engineering & Simulación IoT:** Incluye un generador de datos (`seed_dss.py`) que simula un año de telemetría operativa para 1,000 sensores ultrasónicos y 30 camiones recolectores distribuidos en 10 zonas demográficas.
* **Modelado Dimensional:** Base de datos relacional estructurada en tablas de Hechos (Operaciones, Alertas) y Dimensiones (Contenedores, Camiones, Zonas) para facilitar la extracción hacia herramientas OLAP / Power BI.
* **Pipeline de Machine Learning (Integración nativa):**
  * **K-Means:** Algoritmo de clustering para la segmentación de contenedores según prioridad de atención (Crítico, Alerta, Normal).
  * **Decision Tree (Clasificación):** Evaluación histórica para determinar el riesgo inminente de desborde (SÍ/NO).
  * **Random Forest (Regresión):** Predicción de carga volumétrica (toneladas) basada en niveles de llenado, día de la semana y densidad de zona.
* **API RESTful:** Endpoints seguros para el consumo de KPIs, telemetría y ejecución de modelos predictivos desde la capa cliente.

## 🛠️ Stack Tecnológico

* **Core:** Python, Django, Django REST Framework.
* **Data Science:** Scikit-Learn, Pandas, NumPy, Joblib (para serialización `.pkl`).

## 👩‍💻 Desarrolladora
* **Nicol Melany** - *Data Engineering & Backend Architecture*