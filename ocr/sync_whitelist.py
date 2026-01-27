#!/usr/bin/env python3
import os
import psycopg2
from dotenv import load_dotenv

# Cargar entorno
load_dotenv("/srv/ocr/.env")

# Configuración
WHITELIST_TXT = "/srv/ocr/config/whitelist.txt"
DB_CONFIG = {
    'host': os.getenv("DB_HOST", "localhost"),
    'port': os.getenv("DB_PORT", "5432"),
    'database': os.getenv("DB_NAME", "escalera"),
    'user': os.getenv("DB_USER", "entrada"),
    'password': os.getenv("DB_PASSWORD", "neta2024")
}

def sync():
    print(f"📂 Leyendo archivo: {WHITELIST_TXT}")
    
    if not os.path.exists(WHITELIST_TXT):
        print("❌ El archivo whitelist.txt no existe.")
        return

    # Leer patentes del archivo
    patentes_archivo = set()
    with open(WHITELIST_TXT, "r", encoding="utf-8") as f:
        for line in f:
            p = line.strip().upper()
            # Validar longitud mínima para evitar basura
            if len(p) >= 6:
                patentes_archivo.add(p)
    
    print(f"📋 Encontradas {len(patentes_archivo)} patentes en el archivo.")

    try:
        conn = psycopg2.connect(**DB_CONFIG)
        cur = conn.cursor()

        # Insertar en la base de datos
        inserted = 0
        for placa in patentes_archivo:
            # Insertar si no existe (ON CONFLICT DO NOTHING)
            cur.execute("""
                INSERT INTO whitelist (plate, nota) 
                VALUES (%s, 'Importado desde whitelist.txt') 
                ON CONFLICT (plate) DO NOTHING
            """, (placa,))
            if cur.rowcount > 0:
                inserted += 1
        
        conn.commit()
        print(f"✅ Sincronización completada.")
        print(f"📥 Se insertaron {inserted} nuevas patentes en la base de datos.")
        
        # Verificar total
        cur.execute("SELECT COUNT(*) FROM whitelist")
        total = cur.fetchone()[0]
        print(f"📊 Total en base de datos: {total}")

        cur.close()
        conn.close()

    except Exception as e:
        print(f"💥 Error de conexión a la base de datos: {e}")

if __name__ == "__main__":
    sync()