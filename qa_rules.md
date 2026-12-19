# Protocolo de QA para Escalera AI (Dashboard)
## Reglas 
# No puedes borrar nada del sistema.
# No puedes modificar nada de la base de datos actual.
# Intenta comprender y entender cuando un vehiculo entra o sale de la empresa. y si tiene escalera o no. En el caso que encuentres un falso positivo o negativo.. informacelo a [EMAIL_ADDRESS]
## Todo lo que hagas se lo debes informar a [EMAIL_ADDRESS] con el archivo qa_result.md adjunto.

## 1. Configuración del Entorno
- **URL Base:** http://0.0.0.0:8051 (según `start_cliente.sh`)
- **Tecnología:** FastAPI + Jinja2 + PostgreSQL + Vanilla JS.

## 2. Credenciales de Acceso
El sistema usa autenticación con usuario y contraseña. Las credenciales de prueba no se versionan: se pasan por variables de entorno o gestor de secretos.
- **Usuario:** variable de entorno `QA_USER`
- **Password:** variable de entorno `QA_PASSWORD`
*(Los usuarios viven en la tabla `users`; ver `routes_auth.py`.)*

## 3. Misión de Prueba (Checklist)

### Fase A: Autenticación
1. Navega a `/`. Debería redirigir a `/login`.
2. Intenta ingresar con credenciales falsas (espera error).
3. Ingresa con las credenciales válidas.

### Fase B: Dashboard Principal (`monitor.html`)
1. **Carga de KPIs:** Verifica que los números en las tarjetas superiores (Total, Entra, Sale) no sean "NaN" o "-".
2. **Gráfico:** Verifica que el `canvas id="chart1"` se renderice (no esté vacío).
3. **Tabla de Eventos:**
   - Haz scroll hacia abajo para verificar la paginación infinita ("Cargando eventos...").
   - Pasa el mouse sobre una miniatura de imagen.
   - Haz clic en una imagen para abrir el Modal (`imageModal`).
4. **Filtros:**
   - Cambia el filtro "Dirección" a "Entra" y pulsa "Actualizar". Verifica que la tabla cambie.
   - Prueba el filtro de fechas (ej: ayer a hoy).

### Fase C: APIs Críticas
Verifica en la consola del navegador (Network tab) que estas llamadas retornen 200 OK:
- `GET /api/kpis`
- `GET /api/events`
- `GET /api/latest-event-id` (Polling cada 10s)

### Fase D: Configuración (Modales)
1. Abre el botón de engranaje (Configuración).
2. Navega entre las pestañas "Listas de Acceso", "Reportes" y "Mantenimiento".
3. **PELIGRO:** NO ejecutes botones de "Limpieza Masiva" ni "Borrar" evidencias. Solo verifica que los botones existan.

## 4. Reporte de Errores
Genera un archivo `qa_result.md` con:
- Estado HTTP de las APIs.
- Errores de JavaScript en consola.
- Si las imágenes en base64 se renderizan correctamente o aparecen rotas.

## 5. informe 
- al finalizar envia un mail a [EMAIL_ADDRESS] con el archivo qa_result.md adjunto. 
por otra parte 

