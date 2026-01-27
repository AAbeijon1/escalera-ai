import requests
import base64

BASE_URL = "http://localhost:8051"

def test_manual_entry_timestamp():
    # 1. Prepare dummy data
    dummy_img = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    
    # 2. Define a past timestamp
    past_timestamp = "2024-01-01T12:00:00"
    
    payload = {
        "plate": "TEST_MANUAL_TS",
        "direction": "IN",
        "has_escalera": False,
        "camera_id": 16,
        "img_plate_b64": dummy_img,
        "img_auto_b64": dummy_img,
        "event_timestamp": past_timestamp
    }

    # 3. Send Request
    print("Enviando request...")
    resp = requests.post(f"{BASE_URL}/api/v2/events/manual-entry", json=payload)
    
    if resp.status_code != 200:
        print(f"FAILED: {resp.text}")
        return

    print(f"Status Code: {resp.status_code}")
    try:
        data = resp.json()
    except Exception:
        print(f"Body: {resp.text}")
        return
    if not data.get("ok"):
        print(f"FAILED JSON: {data}")
        return

    event_id = data["event_id"]
    print(f"Evento creado con ID: {event_id}")

    # 4. Verify Timestamp
    # Fetch the event details to confirm timestamp
    # Note: currently there isn't a direct "get_event_by_id" simple endpoint detailed, 
    # but we can check if it appears in the list if we filter by that date.
    
    print("Verificando fecha...")
    
    # Check simple events list (or we could query DB directly if we had python access, which verify scripts usually do)
    # Let's use the DB access for robust verification
    import psycopg2
    import os
    
    conn = psycopg2.connect(
        host="localhost",
        database="escalera",
        user="postgres", # Assuming from dashboard config
        password="" 
    )
    
    cur = conn.cursor()
    cur.execute("SELECT event_timestamp FROM events WHERE event_id = %s", (event_id,))
    row = cur.fetchone()
    
    if not row:
        print("FATAL: Evento no encontrado en DB")
    else:
        db_ts = row[0]
        print(f"Timestamp en DB: {db_ts}")
        
        # Check if it matches roughly (ignoring timezone subtle diffs for now)
        str_ts = str(db_ts).replace(" ", "T")
        if "2024-01-01" in str_ts:
            print("✅ TEST PASSED: La fecha en base de datos coincide con la enviada.")
            
            # Cleanup
            cur.execute("DELETE FROM events WHERE event_id = %s", (event_id,))
            conn.commit()
            print("Cleanup OK")
        else:
            print(f"❌ TEST FAILED: Se esperaba 2024-01-01..., llegó {str_ts}")

    conn.close()

if __name__ == "__main__":
    test_manual_entry_timestamp()
