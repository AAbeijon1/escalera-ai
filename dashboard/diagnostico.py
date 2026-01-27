#!/usr/bin/env python3
import os
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv

load_dotenv()

# Configuración DB
DB_CONFIG = {
    'host': os.getenv('DB_HOST', 'localhost'),
    'port': os.getenv('DB_PORT', '5432'),
    'database': os.getenv('DB_NAME', 'escalera_ale'),
    'user': os.getenv('DB_USER', 'postgres'),
    'password': os.getenv('DB_PASSWORD', 'neta2024')
}

print("🔍 Diagnóstico de base de datos...")
print(f"DB: {DB_CONFIG['database']}@{DB_CONFIG['host']}:{DB_CONFIG['port']}")
print(f"User: {DB_CONFIG['user']}")
print()

try:
    conn = psycopg2.connect(**DB_CONFIG)
    print("✅ Conexión exitosa a la base de datos")
except Exception as e:
    print(f"❌ Error de conexión: {e}")
    exit(1)

try:
    with conn.cursor() as cur:
        # Verificar si existen las tablas
        cur.execute("""
            SELECT EXISTS (
                SELECT FROM information_schema.tables 
                WHERE table_schema = 'public' 
                AND table_name = 'tracking'
            );
        """)
        tracking_exists = cur.fetchone()[0]
        print(f"✅ Tabla 'tracking' existe: {tracking_exists}")

        cur.execute("""
            SELECT EXISTS (
                SELECT FROM information_schema.tables 
                WHERE table_schema = 'public' 
                AND table_name = 'events'
            );
        """)
        events_exists = cur.fetchone()[0]
        print(f"✅ Tabla 'events' existe: {events_exists}")

        if tracking_exists:
            # Verificar columnas en tracking
            cur.execute("""
                SELECT column_name, data_type
                FROM information_schema.columns
                WHERE table_name = 'tracking'
                ORDER BY ordinal_position;
            """)
            tracking_cols = cur.fetchall()
            print(f"\n📋 Columnas en 'tracking' ({len(tracking_cols)}):")
            for col in tracking_cols:
                print(f"  - {col[0]} ({col[1]})")

        if events_exists:
            # Verificar columnas en events
            cur.execute("""
                SELECT column_name, data_type
                FROM information_schema.columns
                WHERE table_name = 'events'
                ORDER BY ordinal_position;
            """)
            events_cols = cur.fetchall()
            print(f"\n📋 Columnas en 'events' ({len(events_cols)}):")
            for col in events_cols:
                print(f"  - {col[0]} ({col[1]})")

        # Contar registros
        if tracking_exists:
            cur.execute("SELECT COUNT(*) FROM tracking;")
            count_tracking = cur.fetchone()[0]
            print(f"\n📊 Total registros en 'tracking': {count_tracking}")

        if events_exists:
            cur.execute("SELECT COUNT(*) FROM events;")
            count_events = cur.fetchone()[0]
            print(f"📊 Total registros en 'events': {count_events}")

        # Verificar si hay registros que coincidan entre ambas tablas (JOIN)
        if tracking_exists and events_exists:
            cur.execute("""
                SELECT COUNT(*) 
                FROM tracking t
                JOIN events e ON t.track_id = e.track_id;
            """)
            count_joined = cur.fetchone()[0]
            print(f"📊 Registros con JOIN tracking-events: {count_joined}")

except Exception as e:
    print(f"❌ Error durante el diagnóstico: {e}")

finally:
    conn.close()
    print("\n✅ Diagnóstico completado")