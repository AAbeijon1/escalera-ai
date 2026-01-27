
import psycopg2
try:
    conn = psycopg2.connect(host='localhost', database='escalera', user='entrada', password='neta2024')
    conn.autocommit = True
    cur = conn.cursor()
    print("Attempting test insert...")
    # Using small dummy bytes for image fields
    dummy_data = psycopg2.Binary(b'dummy')
    cur.execute("INSERT INTO events (track_id, camera_id, has_escalera, direccion, img_auto, img_patente, img_parabrisas, patente_norm, patente_is_valid, event_timestamp) VALUES (999999, 16, false, 'IN', %s, %s, NULL, 'TEST000', true, now())", (dummy_data, dummy_data))
    print("✅ Insert success!")
    cur.execute("DELETE FROM events WHERE track_id = 999999")
    print("Cleanup done.")
except Exception as e:
    print(f"❌ Insert failed: {e}")
finally:
    if 'conn' in locals():
        conn.close()
