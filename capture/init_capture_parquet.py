import os
import sys
import pandas as pd
from datetime import datetime
from zoneinfo import ZoneInfo

# === Configuración ===
PARQUET_PATH = "/root/AppEscalera/services/capture/data/capture.parquet"
TZ = ZoneInfo("America/Argentina/Buenos_Aires")


def create_initial_parquet(timestamp_naive_or_aware):
    """
    Crea o reemplaza el archivo capture.parquet con una única entrada de timestamp dado.
    El timestamp debe ser naive (sin tz) o aware (con tz); lo estandarizamos a naive (ART).
    """
    # Normalizar a datetime naive en ART
    if timestamp_naive_or_aware.tzinfo is None:
        # Asumimos que es ART si no tiene tz
        dt = timestamp_naive_or_aware.replace(tzinfo=TZ)
    else:
        dt = timestamp_naive_or_aware.astimezone(TZ)

    # Guardamos como naive en ART (como hace tu script principal)
    dt_naive = dt.replace(tzinfo=None)

    # Crear DataFrame
    df = pd.DataFrame([{
        'timestamp': dt_naive,
        'filename': '',  # vacío: no hay archivo aún
        'saved': False,  # no se ha guardado nada todavía
        'download_duration_sec': 0.0,
        'original_size_bytes': 0,
        'final_size_bytes': 0,
        'frame_count': 0
    }])

    # Asegurar tipos correctos (evitar warnings de PyArrow)
    df['timestamp'] = pd.to_datetime(df['timestamp'])
    df['saved'] = df['saved'].astype(bool)
    df['download_duration_sec'] = df['download_duration_sec'].astype(float)
    df['original_size_bytes'] = df['original_size_bytes'].astype(int)
    df['final_size_bytes'] = df['final_size_bytes'].astype(int)
    df['frame_count'] = df['frame_count'].astype(int)

    # Guardar
    os.makedirs(os.path.dirname(PARQUET_PATH), exist_ok=True)
    df.to_parquet(PARQUET_PATH, index=False)
    print(f"✅ Archivo creado: {PARQUET_PATH}")
    print(f"   Último timestamp registrado: {dt_naive} (naive, ART)")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Uso: python init_capture_parquet.py 'YYYY-MM-DD HH:MM:SS'")
        print("Ejemplo: python init_capture_parquet.py '2025-11-20 14:30:00'")
        sys.exit(1)

    try:
        # Interpretar la cadena como datetime *naive* (asumimos ART)
        dt_str = sys.argv[1]
        dt_naive = datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S")
        # Opcional: podrías hacerlo aware primero, pero para compatibilidad con tu script, naive es suficiente
        create_initial_parquet(dt_naive)
    except ValueError as e:
        print(f"❌ Error de formato: {e}")
        print("Formato esperado: 'YYYY-MM-DD HH:MM:SS'")
        sys.exit(1)
    except Exception as e:
        print(f"💥 Error inesperado: {e}")
        sys.exit(1)