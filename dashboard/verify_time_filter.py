
import os
import requests
import psycopg2
from datetime import datetime, timedelta
import time
from dotenv import load_dotenv

load_dotenv()

# Configuration
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_NAME = os.getenv("DB_NAME", "escalera")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASS = os.getenv("DB_PASSWORD", "")
BASE_URL = "http://localhost:8051"

def get_db_connection():
    return psycopg2.connect(
        host=DB_HOST,
        database=DB_NAME,
        user=DB_USER,
        password=DB_PASS
    )

def setup_test_data():
    conn = get_db_connection()
    cur = conn.cursor()
    
    # Clean up old test data if any
    cur.execute("DELETE FROM events WHERE patente_norm LIKE 'TEST%'")
    
    # Create timestamps
    base_time = datetime.now().replace(microsecond=0)
    
    # Event 1: Today at 10:00 (Should be IN range 1)
    t1 = base_time.replace(hour=10, minute=0, second=0)
    
    # Event 2: Today at 12:00 (Should be IN range 1)
    t2 = base_time.replace(hour=12, minute=0, second=0)
    
    # Event 3: Today at 14:00 (Should be OUT range 1, IN range 2)
    t3 = base_time.replace(hour=14, minute=0, second=0)
    
    # Insert events
    events = [
        (t1, 'TEST01'),
        (t2, 'TEST02'),
        (t3, 'TEST03')
    ]
    
    track_id_counter = 999000
    for ts, plate in events:
        track_id_counter += 1
        cur.execute("""
            INSERT INTO events (event_timestamp, camera_id, direccion, patente_norm, has_escalera, patente_is_valid, track_id, img_auto, img_patente, img_parabrisas)
            VALUES (%s, 1, 'IN', %s, FALSE, TRUE, %s, '\\x00', '\\x00', '\\x00')
            RETURNING event_id
        """, (ts, plate, track_id_counter))
        
    conn.commit()
    conn.close()
    print("Test data inserted.")
    return base_time

def test_time_filter(base_time):
    # Test Range 1: 09:00 to 13:00 -> Should see TEST01 and TEST02, but NOT TEST03
    t_start = base_time.replace(hour=9, minute=0, second=0).strftime('%Y-%m-%dT%H:%M')
    t_end = base_time.replace(hour=13, minute=0, second=0).strftime('%Y-%m-%dT%H:%M')
    
    print(f"Testing range: {t_start} to {t_end}")
    
    session = requests.Session()
    # Login
    login_url = f"{BASE_URL}/login"
    login_data = {"username": os.getenv("DASHBOARD_USER", ""), "password": os.getenv("DASHBOARD_PASSWORD", ""), "next": "/"}
    try:
        r = session.post(login_url, data=login_data)
        r.raise_for_status()
    except Exception as e:
        print(f"Login failed: {e}")
        exit(1)

    url = f"{BASE_URL}/api/v2/events"
    params = {
        'date_from': t_start,
        'date_to': t_end,
        'search_placa': 'TEST'
    }
    
    try:
        response = session.get(url, params=params)
        response.raise_for_status()
        
        try:
            data = response.json()
        except ValueError:
            print("Response is not JSON:")
            print(response.text)
            exit(1)
        
        items = data.get('items', [])
        plates = [i['patente'] for i in items]
        print(f"Found plates: {plates}")
        
        assert 'TEST01' in plates, "TEST01 should be present"
        assert 'TEST02' in plates, "TEST02 should be present"
        assert 'TEST03' not in plates, "TEST03 should NOT be present"
        
        print("Range 1 Test PASSED")
        
    except Exception as e:
        print(f"Range 1 Test FAILED: {e}")
        exit(1)

    # Test Range 2: 13:00 to 15:00 -> Should see TEST03
    t_start_2 = base_time.replace(hour=13, minute=0, second=0).strftime('%Y-%m-%dT%H:%M')
    t_end_2 = base_time.replace(hour=15, minute=0, second=0).strftime('%Y-%m-%dT%H:%M')
    
    print(f"Testing range: {t_start_2} to {t_end_2}")
    
    params['date_from'] = t_start_2
    params['date_to'] = t_end_2
    
    try:
        response = session.get(url, params=params)
        response.raise_for_status()
        data = response.json()
        
        items = data.get('items', [])
        plates = [i['patente'] for i in items]
        print(f"Found plates: {plates}")
        
        assert 'TEST03' in plates, "TEST03 should be present"
        assert 'TEST01' not in plates, "TEST01 should NOT be present"
        
        print("Range 2 Test PASSED")
        
    except Exception as e:
        print(f"Range 2 Test FAILED: {e}")
        exit(1)

def cleanup():
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM events WHERE patente_norm LIKE 'TEST%'")
    conn.commit()
    conn.close()
    print("Cleanup done.")

if __name__ == "__main__":
    try:
        base_time = setup_test_data()
        # Wait a bit just in case
        time.sleep(1)
        test_time_filter(base_time)
    finally:
        cleanup()
