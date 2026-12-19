
import os
import psycopg2
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

# Configuration
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_NAME = os.getenv("DB_NAME", "escalera")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASS = os.getenv("DB_PASSWORD", "")

def get_db_connection():
    return psycopg2.connect(
        host=DB_HOST,
        database=DB_NAME,
        user=DB_USER,
        password=DB_PASS
    )

def check_data():
    conn = get_db_connection()
    cur = conn.cursor()
    
    # Check for events on Jan 19th 2026
    query = """
    SELECT count(*) 
    FROM events 
    WHERE event_timestamp >= '2026-01-19 00:00:00' 
      AND event_timestamp < '2026-01-20 00:00:00'
    """
    cur.execute(query)
    count = cur.fetchone()[0]
    print(f"Events on 2026-01-19: {count}")
    
    # Check for events on Jan 18th 2026 just in case
    query = """
    SELECT count(*) 
    FROM events 
    WHERE event_timestamp >= '2026-01-18 00:00:00' 
      AND event_timestamp < '2026-01-19 00:00:00'
    """
    cur.execute(query)
    count_26 = cur.fetchone()[0]
    print(f"Events on 2026-01-18: {count_26}")

    # Show a few sample timestamps if any
    if count > 0:
        query = """
        SELECT event_timestamp, patente_norm 
        FROM events 
        WHERE event_timestamp >= '2026-01-19 00:00:00' 
          AND event_timestamp < '2026-01-20 00:00:00'
        LIMIT 5
        """
        cur.execute(query)
        rows = cur.fetchall()
        print("Sample events:")
        for r in rows:
            print(r)

    conn.close()

def check_api():
    print("\n--- Checking API ---")
    import requests
    BASE_URL = "http://localhost:8051"
    
    session = requests.Session()
    login_url = f"{BASE_URL}/login"
    login_data = {"username": os.getenv("DASHBOARD_USER", ""), "password": os.getenv("DASHBOARD_PASSWORD", ""), "next": "/"}
    try:
        r = session.post(login_url, data=login_data)
        r.raise_for_status()
    except Exception as e:
        print(f"Login failed: {e}")
        return

    # Check range 2026-01-18 00:00 to 2026-01-20 00:00
    url = f"{BASE_URL}/api/v2/events"
    params = {
        'date_from': '2026-01-18T00:00',
        'date_to': '2026-01-20T00:00',
        'limit': 20,
        'page': 1
    }
    
    print(f"Requesting: {url} with params {params}")
    try:
        response = session.get(url, params=params)
        response.raise_for_status()
        data = response.json()
        items = data.get('items', [])
        print(f"API returned {len(items)} items.")
        if len(items) > 0:
            print("First item:", items[0]['fecha_hora'])
    except Exception as e:
        print(f"API request failed: {e}")
        if 'response' in locals():
            print(response.text[:500])

if __name__ == "__main__":
    check_data()
    check_api()
