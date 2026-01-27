
import requests
import json
from datetime import datetime

BASE_URL = "http://localhost:8050/api/kpis"
EVENTS_URL = "http://localhost:8050/api/events"

def get_latest_event_date():
    try:
        r = requests.get(EVENTS_URL, params={'limit': 1})
        if r.status_code == 200:
            data = r.json()
            items = data.get('items', [])
            if items:
                print(f"Latest event date: {items[0].get('ts')}")
                return items[0].get('ts')
    except Exception as e:
        print(f"Error getting latest event: {e}")
    return None

def test_dates(d_from, d_to):
    params = {}
    if d_from: params['date_from'] = d_from
    if d_to: params['date_to'] = d_to
    
    print(f"Testing with: {params}")
    try:
        r = requests.get(BASE_URL, params=params)
        print(f"Status: {r.status_code}")
        if r.status_code == 200:
            data = r.json()
            print(f"Total Eventos (KPIs): {data.get('total_eventos')}")
        else:
            print(f"Error: {r.text}")
    except Exception as e:
        print(f"Exception: {e}")
    print("-" * 30)

if __name__ == "__main__":
    latest_ts = get_latest_event_date()
    
    # Test 1: No dates (Baseline)
    print("TEST 1: No filters")
    test_dates(None, None)
    
    if latest_ts:
        # Construct a range that SHOULD include the latest event
        # 2026-01-19
        dt = datetime.fromisoformat(latest_ts)
        d_str = dt.strftime("%Y-%m-%d") # ISO
        
        print(f"TEST 2: Exact date {d_str} (ISO)")
        test_dates(d_str, d_str)

        # Try DD/MM/YYYY
        d_str_2 = dt.strftime("%d/%m/%Y")
        print(f"TEST 3: Exact date {d_str_2} (DD/MM/YYYY)")
        test_dates(d_str_2, d_str_2)
        
        # Try finding NOTHING (Future date)
        print("TEST 4: Future date (2030-01-01)")
        test_dates("2030-01-01", "2030-01-01")
