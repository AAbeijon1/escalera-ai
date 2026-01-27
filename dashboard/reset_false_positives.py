import os
import psycopg2
from dotenv import load_dotenv

load_dotenv("/srv/dashboard/.env")

DB_CONFIG = {
    'host': os.getenv('DB_HOST', 'localhost'),
    'port': os.getenv('DB_PORT', '5432'),
    'database': os.getenv('DB_NAME', 'escalera'),
    'user': os.getenv('DB_USER', 'postgres'),
    'password': os.getenv('DB_PASSWORD', ''),
}

def wipe_ai_memory():
    print("☢️  INICIANDO RESET TOTAL DE MEMORIA IA...")
    print("    Se olvidarán todas las revisiones pasadas.")
    print("    Los eventos volverán a estar 'pendientes de revisión'.")

    conn = psycopg2.connect(**DB_CONFIG)
    cur = conn.cursor()

    try:
        # 1. Obtener todos los IDs que la IA ha tocado alguna vez
        cur.execute("SELECT event_id FROM ai_deep_clean_log")
        rows = cur.fetchall()
        ids = [r[0] for r in rows]

        if not ids:
            print("✅ La memoria ya está vacía. No hay nada que borrar.")
            return

        print(f"📉 Se encontraron {len(ids)} eventos en la memoria de la IA.")
        ids_tuple = tuple(ids)

        # 2. Eliminar los overrides (Las decisiones de "Tiene escalera" que tomó la IA)
        print("    🔙 Eliminando decisiones previas de la IA (overrides)...")
        cur.execute("DELETE FROM events_user_override WHERE event_id IN %s", (ids_tuple,))

        # 3. Restaurar el estado original en la tabla de eventos
        # (Esto hace que vuelvan a aparecer como 'SIN Escalera' para que el filtro los capte)
        print("    🔙 Restaurando estado original a 'SIN Escalera'...")
        cur.execute("UPDATE events SET has_escalera = FALSE WHERE event_id IN %s", (ids_tuple,))

        # 4. Vaciar la tabla de memoria
        print("    🧠 Vaciando la tabla de memoria (Lobotomía)...")
        cur.execute("DELETE FROM ai_deep_clean_log")
        # Opcional: Reiniciar la tabla completamente
        # cur.execute("TRUNCATE TABLE ai_deep_clean_log") 

        conn.commit()
        print("✅ RESET TOTAL COMPLETADO.")
        print("🚀 El sistema está limpio. La próxima ejecución de 'Limpieza Masiva' procesará todo desde cero.")

    except Exception as e:
        conn.rollback()
        print(f"❌ Error crítico: {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    confirm = input("¿Estás seguro de borrar TODA la memoria de la IA? (s/n): ")
    if confirm.lower() == 's':
        wipe_ai_memory()
    else:
        print("Cancelado.")