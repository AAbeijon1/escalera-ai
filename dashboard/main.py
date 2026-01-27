# /srv/dashboard/main.py
import os
import base64
from typing import Optional
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv
from fastapi import FastAPI, Query, Body, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse

load_dotenv()

DB_CONFIG = {
    'host': os.getenv('DB_HOST', 'localhost'),
    'port': os.getenv('DB_PORT', '5432'),
    'database': os.getenv('DB_NAME', 'escalera'),
    'user': os.getenv('DB_USER', 'postgres'),
    'password': os.getenv('DB_PASSWORD', ''),
}

TEMPLATES_DIR = os.path.join(os.path.dirname(__file__), "templates")
app = FastAPI(title="Escaleras – Dashboard (PostgreSQL)")

# -------------------- DB utils --------------------
def ensure_schema():
    try:
        with psycopg2.connect(**DB_CONFIG) as con:
            cur = con.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS events_user_override (
                    event_id BIGINT PRIMARY KEY REFERENCES events(event_id) ON DELETE CASCADE,
                    user_plate TEXT,
                    user_auth BOOLEAN,
                    user_direction TEXT,
                    user_has_escalera BOOLEAN,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
            cur.execute("ALTER TABLE events_user_override ADD COLUMN IF NOT EXISTS user_direction TEXT;")
            cur.execute("ALTER TABLE events_user_override ADD COLUMN IF NOT EXISTS user_has_escalera BOOLEAN;")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS events_deleted (
                    event_id BIGINT PRIMARY KEY,
                    deleted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
            con.commit()
            print("✅ Esquema DB verificado.")
    except Exception as e:
        print(f"❌ Error esquema DB: {e}")

def placa_autorizada_db(cur, patente_txt: Optional[str], user_auth: Optional[bool], db_is_valid: Optional[bool]) -> bool:
    # 1. Si hay override manual del usuario, eso manda.
    if user_auth is not None: return user_auth
    
    # 2. Si no hay patente, falso.
    if not patente_txt: return False
    
    # 3. Consultar Whitelist real en DB
    try:
        cur.execute("SELECT 1 FROM whitelist WHERE plate = %s LIMIT 1", (patente_txt,))
        return cur.fetchone() is not None
    except psycopg2.ProgrammingError:
        return False
# -------------------- FILTRO DE FECHAS ROBUSTO --------------------
from datetime import datetime

def parse_date_str(date_str: str) -> str:
    """Intenta parsear fechas en varios formatos y devuelve YYYY-MM-DD."""
    if not date_str: return None
    date_str = date_str.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(date_str, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    # Si falla todo, devolvemos como está y que sea lo que Dios quiera (o error SQL)
    return date_str

# -------------------- FILTROS SQL (Core Logic) --------------------
def build_query_filters(date_from, date_to, camera_id, direccion, estado, search_placa, alert_type):
    where = ["1=1"]
    params = []

    # 1. Filtros Universales (Aplican SIEMPRE)
    if search_placa:
        where.append("COALESCE(o.user_plate, e.patente_norm) ILIKE %s")
        params.append(f"%{search_placa.strip()}%")
    
    if camera_id is not None:
        where.append("e.camera_id = %s")
        params.append(camera_id)

    # ✅ CORRECCIÓN: Dirección y Estado ahora son UNIVERSALES
    # Permiten filtrar la lista de resultados incluso en modo Alerta
    if direccion:
        target_dir = {"Entra": "IN", "Sale": "OUT"}[direccion]
        where.append("COALESCE(o.user_direction, e.direccion) = %s")
        params.append(target_dir)
        
    if estado in ("CON", "SIN"):
        target_esc = True if estado == "CON" else False
        where.append("COALESCE(o.user_has_escalera, e.has_escalera) = %s")
        params.append(target_esc)

    # 2. Lógica de Fechas y Alertas
    if alert_type:
        # MODO ALERTA: Fechas filtran la DETECCIÓN, pero mostramos historial completo
        sub_where_dates = ""
        sub_params = []
        if date_from:
            d_ok = parse_date_str(date_from)
            sub_where_dates += " AND e2.event_timestamp >= %s::date"
            sub_params.append(d_ok)
        if date_to:
            d_ok = parse_date_str(date_to)
            sub_where_dates += " AND e2.event_timestamp <= (%s::date + INTERVAL '1 day')"
            sub_params.append(d_ok)
            
        if alert_type == "LOST": # Perdió: Entra SIN, tras haber Salido CON
            query_logic = f"""
                COALESCE(o.user_plate, e.patente_norm) IN (
                    SELECT DISTINCT COALESCE(o2.user_plate, e2.patente_norm)
                    FROM events e2
                    LEFT JOIN events_user_override o2 ON e2.event_id = o2.event_id
                    WHERE (COALESCE(o2.user_direction, e2.direccion) = 'IN') 
                      AND (COALESCE(o2.user_has_escalera, e2.has_escalera) = FALSE)
                      {sub_where_dates}
                      AND (
                          SELECT CASE WHEN (COALESCE(po.user_direction, p.direccion) = 'OUT' AND COALESCE(po.user_has_escalera, p.has_escalera) = TRUE) THEN 1 ELSE 0 END
                          FROM events p
                          LEFT JOIN events_user_override po ON p.event_id = po.event_id
                          WHERE COALESCE(po.user_plate, p.patente_norm) = COALESCE(o2.user_plate, e2.patente_norm)
                          AND p.event_timestamp < e2.event_timestamp
                          ORDER BY p.event_timestamp DESC
                          LIMIT 1
                      ) = 1
                )
            """
            where.append(query_logic)
            params.extend(sub_params)

        elif alert_type == "GAINED": # Ganó: Entra CON, tras haber Salido SIN
            query_logic = f"""
                COALESCE(o.user_plate, e.patente_norm) IN (
                    SELECT DISTINCT COALESCE(o2.user_plate, e2.patente_norm)
                    FROM events e2
                    LEFT JOIN events_user_override o2 ON e2.event_id = o2.event_id
                    WHERE (COALESCE(o2.user_direction, e2.direccion) = 'IN') 
                      AND (COALESCE(o2.user_has_escalera, e2.has_escalera) = TRUE)
                      {sub_where_dates}
                      AND (
                          SELECT CASE WHEN (COALESCE(po.user_direction, p.direccion) = 'OUT' AND COALESCE(po.user_has_escalera, p.has_escalera) = FALSE) THEN 1 ELSE 0 END
                          FROM events p
                          LEFT JOIN events_user_override po ON p.event_id = po.event_id
                          WHERE COALESCE(po.user_plate, p.patente_norm) = COALESCE(o2.user_plate, e2.patente_norm)
                          AND p.event_timestamp < e2.event_timestamp
                          ORDER BY p.event_timestamp DESC
                          LIMIT 1
                      ) = 1
                )
            """
            where.append(query_logic)
            params.extend(sub_params)


    # 3. Fecha (Universal): Aplican a la VISTA siempre
    # Antes solo aplicaba en else (Modo Normal), ahora aplica siempre.
    if date_from:
        d_ok = parse_date_str(date_from)
        where.append("e.event_timestamp >= %s::date")
        params.append(d_ok)
    if date_to:
        d_ok = parse_date_str(date_to)
        where.append("e.event_timestamp <= (%s::date + INTERVAL '1 day')")
        params.append(d_ok)

    return where, params

# -------------------- API ENDPOINTS --------------------
@app.get("/api/kpis")
def api_kpis(
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    camera_id: Optional[int] = Query(None),
    direccion: Optional[str] = Query(None),
    estado: Optional[str] = Query(None),
    search_placa: Optional[str] = Query(None),
    wl_filter: Optional[str] = Query(None),
    alert_type: Optional[str] = Query(None),
):
    with psycopg2.connect(**DB_CONFIG) as con:
        cur = con.cursor(cursor_factory=RealDictCursor)
        where, params = build_query_filters(date_from, date_to, camera_id, direccion, estado, search_placa, alert_type)

        sql = f"""
        SELECT e.event_id, e.has_escalera, e.patente_norm, e.patente_is_valid, e.direccion,
               o.user_plate, o.user_auth, o.user_direction, o.user_has_escalera
        FROM events e
        LEFT JOIN events_user_override o ON e.event_id = o.event_id
        WHERE {' AND '.join(where)}
        """
        cur.execute(sql, params)
        rows = cur.fetchall()

        items = []
        wl_hits = 0
        by_dir_estado = { "Entra": {"CON": 0, "SIN": 0}, "Sale":  {"CON": 0, "SIN": 0} }
        estado_counts = {"CON": 0, "SIN": 0}

        for r in rows:
            plate_txt = r["user_plate"] or r["patente_norm"]
            is_auth = placa_autorizada_db(cur, plate_txt, r["user_auth"], r["patente_is_valid"])
            if wl_filter == "ONLY_HIT" and not is_auth: continue
            if wl_filter == "ONLY_NOHIT" and is_auth: continue

            items.append(r)
            if is_auth: wl_hits += 1
            
            raw_dir = r["user_direction"] or r["direccion"]
            dir_label = "Entra" if raw_dir == "IN" else "Sale"
            
            eff_esc = r["user_has_escalera"] if r["user_has_escalera"] is not None else r["has_escalera"]
            est_lbl = "CON" if eff_esc else "SIN"
            
            if dir_label in by_dir_estado:
                by_dir_estado[dir_label][est_lbl] += 1
            estado_counts[est_lbl] += 1

        total = len(items)
        diferencia = by_dir_estado["Entra"]["CON"] - by_dir_estado["Sale"]["CON"]

        return {
            "total_eventos": total,
            "por_direccion": {
                "Entra": by_dir_estado["Entra"]["CON"] + by_dir_estado["Entra"]["SIN"],
                "Sale": by_dir_estado["Sale"]["CON"] + by_dir_estado["Sale"]["SIN"]
            },
            "estado": {k:v for k,v in estado_counts.items()},
            "estado_counts": estado_counts,
            "ocr_count": sum(1 for r in items if r["patente_norm"] or r["user_plate"]),
            "wl_hits": wl_hits,
            "by_dir_estado": by_dir_estado, 
            "diferencia_escaleras": diferencia,
        }

@app.get("/api/events")
def api_events(
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    camera_id: Optional[int] = Query(None),
    direccion: Optional[str] = Query(None),
    estado: Optional[str] = Query(None),
    search_placa: Optional[str] = Query(None),
    wl_filter: Optional[str] = Query(None),
    alert_type: Optional[str] = Query(None),
    limit: int = Query(30),
    offset: int = Query(0),
):
    with psycopg2.connect(**DB_CONFIG) as con:
        cur = con.cursor(cursor_factory=RealDictCursor)
        where, params = build_query_filters(date_from, date_to, camera_id, direccion, estado, search_placa, alert_type)

        sql = f"""
        SELECT e.event_id, e.event_timestamp, e.camera_id, e.direccion, e.has_escalera,
               e.patente_norm, e.patente_is_valid, o.user_plate, o.user_auth, o.user_direction, o.user_has_escalera,
               e.img_auto_thumb, e.img_patente_thumb, e.img_parabrisas_thumb
        FROM events e
        LEFT JOIN events_user_override o ON e.event_id = o.event_id
        WHERE {' AND '.join(where)}
        ORDER BY e.event_timestamp DESC, e.event_id DESC
        LIMIT %s OFFSET %s
        """
        cur.execute(sql, params + [limit, offset])
        rows = cur.fetchall()

        out = []
        for r in rows:
            plate_txt = r["user_plate"] or r["patente_norm"]
            is_auth = placa_autorizada_db(cur, plate_txt, r["user_auth"], r["patente_is_valid"])
            
            if wl_filter == "ONLY_HIT" and not is_auth: continue
            if wl_filter == "ONLY_NOHIT" and is_auth: continue

            def img_to_b64(data): return base64.b64encode(data).decode('utf-8') if data else None

            effective_dir = r["user_direction"] or r["direccion"]
            dir_label = "Entra" if effective_dir == "IN" else "Sale"
            effective_escalera = r["user_has_escalera"] if r["user_has_escalera"] is not None else r["has_escalera"]

            out.append({
                "id": r["event_id"],
                "ts": r["event_timestamp"].isoformat() if r["event_timestamp"] else "",
                "camara_id": r["camera_id"],
                "direccion": dir_label,
                "user_direction": r["user_direction"],
                "has_escalera": effective_escalera,
                "user_has_escalera": r["user_has_escalera"],
                "estado": "CON" if effective_escalera else "SIN",
                "conf": None,
                "plate_pid": r["event_id"],
                "plate_text": plate_txt,
                "plate_conf": None,
                "wl": is_auth,
                "plate_url_thumb": f"data:image/jpeg;base64,{img_to_b64(r['img_patente_thumb'])}",
                "frame_url_thumb": f"data:image/jpeg;base64,{img_to_b64(r['img_auto_thumb'])}",
                "vehiculo_url_thumb": f"data:image/jpeg;base64,{img_to_b64(r['img_parabrisas_thumb'])}",
                "event_id": r["event_id"],
            })
        return {"items": out, "count": len(out)}

# -------------------- Operaciones REST --------------------
@app.get("/api/event/{event_id}/full/{img_type}")
def get_full_image(event_id: int, img_type: str):
    allowed = {"img_auto", "img_patente", "img_parabrisas"}
    if img_type not in allowed: raise HTTPException(400, "Tipo inválido")
    try:
        with psycopg2.connect(**DB_CONFIG) as con:
            cur = con.cursor(cursor_factory=RealDictCursor)
            cur.execute(f"SELECT {img_type} FROM events WHERE event_id = %s", (event_id,))
            row = cur.fetchone()
            if not row or not row[img_type]: raise HTTPException(404, "No image")
            return JSONResponse({"image_b64": base64.b64encode(row[img_type]).decode('utf-8')})
    except Exception: raise HTTPException(500, "Error DB")

@app.post("/api/ocr/update")
def api_ocr_update(pid: int = Body(..., embed=True), user_plate: str=Body(None), user_auth: bool=Body(None)):
    try:
        with psycopg2.connect(**DB_CONFIG) as con:
            cur = con.cursor()
            cur.execute("SELECT 1 FROM events_user_override WHERE event_id=%s", (pid,))
            if cur.fetchone():
                if user_plate: cur.execute("UPDATE events_user_override SET user_plate=%s WHERE event_id=%s", (user_plate, pid))
                if user_auth is not None: cur.execute("UPDATE events_user_override SET user_auth=%s WHERE event_id=%s", (user_auth, pid))
            else:
                cur.execute("INSERT INTO events_user_override (event_id, user_plate, user_auth) VALUES (%s,%s,%s)", (pid, user_plate, user_auth))
            if user_auth and user_plate:
                cur.execute("INSERT INTO whitelist (plate) VALUES (%s) ON CONFLICT DO NOTHING", (user_plate,))
            con.commit()
        return {"ok": True}
    except Exception as e: raise HTTPException(500, str(e))

@app.post("/api/direction/update")
def api_dir_update(event_id: int = Body(..., embed=True), new_direction: str = Body(..., embed=True)):
    try:
        with psycopg2.connect(**DB_CONFIG) as con:
            cur = con.cursor()
            cur.execute("INSERT INTO events_user_override (event_id, user_direction) VALUES (%s, %s) ON CONFLICT (event_id) DO UPDATE SET user_direction = EXCLUDED.user_direction", (event_id, new_direction))
            con.commit()
        return {"ok": True}
    except Exception as e: raise HTTPException(500, str(e))

@app.post("/api/escalera/update")
def api_esc_update(event_id: int = Body(..., embed=True), new_has_escalera: bool = Body(..., embed=True)):
    try:
        with psycopg2.connect(**DB_CONFIG) as con:
            cur = con.cursor()
            cur.execute("INSERT INTO events_user_override (event_id, user_has_escalera) VALUES (%s, %s) ON CONFLICT (event_id) DO UPDATE SET user_has_escalera = EXCLUDED.user_has_escalera", (event_id, new_has_escalera))
            con.commit()
        return {"ok": True}
    except Exception as e: raise HTTPException(500, str(e))

@app.delete("/api/event/{event_id}")
def delete_event(event_id: int):
    try:
        with psycopg2.connect(**DB_CONFIG) as con:
            cur = con.cursor()
            cur.execute("INSERT INTO events_deleted (event_id) VALUES (%s)", (event_id,))
            cur.execute("DELETE FROM events WHERE event_id = %s", (event_id,))
            con.commit()
        return {"ok": True}
    except Exception as e: raise HTTPException(500, str(e))

@app.get("/api/wl")
def wl_list():
    with psycopg2.connect(**DB_CONFIG) as con:
        cur = con.cursor(cursor_factory=RealDictCursor)
        cur.execute("SELECT plate, nota FROM whitelist ORDER BY plate")
        return {"items": [{"placa": r["plate"], "nota": r["nota"]} for r in cur.fetchall()]}

@app.post("/api/wl/add")
def wl_add(placa: str=Body(..., embed=True), nota: str=Body(None, embed=True)):
    with psycopg2.connect(**DB_CONFIG) as con:
        con.cursor().execute("INSERT INTO whitelist (plate, nota) VALUES (%s, %s) ON CONFLICT DO NOTHING", (placa, nota))
        con.commit()
    return {"ok": True}

@app.delete("/api/wl/{placa}")
def wl_del(placa: str):
    with psycopg2.connect(**DB_CONFIG) as con:
        con.cursor().execute("DELETE FROM whitelist WHERE plate=%s", (placa,))
        con.commit()
    return {"ok": True}

@app.get("/api/latest-event-id")
def latest_ev():
    with psycopg2.connect(**DB_CONFIG) as con:
        cur = con.cursor()
        cur.execute("SELECT COALESCE(MAX(event_id), 0) FROM events")
        return {"latest_event_id": cur.fetchone()[0]}

@app.get("/", response_class=HTMLResponse)
def index():
    with open(os.path.join(TEMPLATES_DIR, "index.html"), "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())

if __name__ == "__main__":
    ensure_schema()
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8050)