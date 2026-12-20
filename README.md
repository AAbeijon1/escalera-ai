# Escalera AI — Visión por Computadora para Control de Accesos

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](./LICENSE)

![Radiografía técnica de escalera-ai](https://raw.githubusercontent.com/wiki/AAbeijon1/escalera-ai/images/radiografia-tecnica.png)

Sistema de visión por computadora de punta a punta que detecta el ingreso y egreso de
vehículos, determina si llevan escalera y lee la patente de forma automática. Corre sobre
Python + PostgreSQL con servicios event-driven (`LISTEN/NOTIFY`), OCR multimodal con LLM,
doble juez IA para alertas, dashboard FastAPI, reportes por correo y herramientas de
auditoría/forenses.

## Impacto de negocio

- **Control de acceso vehicular automatizado 24/7:** detecta ingresos y egresos, determina si el vehículo lleva escalera y lee la patente sin depender de la revisión manual de grabaciones.
- **Menos falsos positivos:** doble juez IA y validación contra whitelist antes de emitir una alerta.
- **Evidencia y auditoría:** eventos, capturas, reportes automáticos por correo y herramientas forenses para revisar cada caso.
- **Operación desatendida:** pipeline event-driven sobre PostgreSQL, dashboard FastAPI con KPIs y mantenimiento programado.

## 📚 Documentación

Documentación completa en la **[Wiki del proyecto](https://github.com/AAbeijon1/escalera-ai/wiki)**:

- [Arquitectura](https://github.com/AAbeijon1/escalera-ai/wiki/Arquitectura) · [Pipeline de Visión](https://github.com/AAbeijon1/escalera-ai/wiki/Pipeline-de-Vision) · [Dashboard](https://github.com/AAbeijon1/escalera-ai/wiki/Dashboard)
- [Skills y Competencias](https://github.com/AAbeijon1/escalera-ai/wiki/Skills-y-Competencias) · [Ahorro de Tiempo y Procesos](https://github.com/AAbeijon1/escalera-ai/wiki/Ahorro-de-Tiempo)
- [Despliegue y Operación](https://github.com/AAbeijon1/escalera-ai/wiki/Despliegue-y-Operacion) · [Calidad y Roadmap](https://github.com/AAbeijon1/escalera-ai/wiki/Calidad-y-Roadmap)

![Arquitectura del repositorio Escalera-AI](https://raw.githubusercontent.com/wiki/AAbeijon1/escalera-ai/images/arquitectura-repositorio.png)

## 🧩 Módulos

- `capture/`: ingesta de video desde NVR por RTSP en clips de 1 minuto re-muestreados a 4 FPS + manifiesto Parquet.
- `objects/`: detección de vehículos con YOLOv8, ROI include/exclude, modelo custom de partes/escalera (`escaleras.pt`) y tracking.
- `ocr/`: OCR multimodal con LLM (OpenRouter) con formato argentino forzado y corrección difusa contra whitelist.
- `events/`: consolidación `tracking → events` con dirección `IN/OUT` y `has_escalera`.
- `cleanup/`: purga de objetos intermedios ya procesados.
- `dashboard/`: app FastAPI (puerto 8051), KPIs, forense, mantenimiento, alertas y reportes diarios.
- `config/`: esquema SQL (`init_db.sql`, `clean_db.sql`).

## 🛠️ Stack

- **Lenguaje:** Python 3 · Bash · SQL · HTML/CSS/JS
- **Visión:** Ultralytics YOLOv8, OpenCV, NumPy, Shapely
- **Video:** FFmpeg / ffprobe, RTSP
- **IA / OCR:** OpenRouter (SDK OpenAI), `qwen3-vl-30b`, `glm-4.6v`, `rapidfuzz`
- **Datos:** PostgreSQL, `psycopg2`, Parquet, ReportLab
- **Web:** FastAPI, uvicorn, Jinja2, sesiones
- **Operación:** cron, systemd, rsync/SSH, venv, `.env`

## ⚙️ Inicio rápido

```bash
# Base de datos
psql -h <DB_HOST> -U <DB_USER> -d <DB_NAME> -f config/init_db.sql

# Servicios (cada uno en su entorno con .env)
cd capture && python main.py
cd objects && python main.py
cd ocr && python main.py
cd events && python main.py

# Dashboard
cd dashboard && uvicorn app.main:app --host 0.0.0.0 --port 8051
```

## 🔒 Configuración

Las credenciales y variables sensibles se configuran por variables de entorno (`.env`,
excluido de git): base de datos, NVR, OpenRouter, SMTP, intervalos de captura y umbrales
YOLO. No se versionan tokens, contraseñas ni datos de infraestructura.

## 📄 Normas de QA

El protocolo funcional de QA del dashboard está documentado en [`qa_rules.md`](./qa_rules.md).


---

> Plantilla de variables de entorno: [`.env.example`](./.env.example). Las credenciales reales
> se configuran fuera del repositorio (`.env` o gestor de secretos).

## 📄 Licencia

MIT © 2026 Alejandro Abeijón. Ver [`LICENSE`](./LICENSE).
