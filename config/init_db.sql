-- Crear tabla objects (si no existe)
CREATE TABLE IF NOT EXISTS objects (
    id SERIAL PRIMARY KEY,
    camera_id INTEGER NOT NULL,
    file TEXT NOT NULL,
    video_timestamp TIMESTAMP NOT NULL,
    frame INTEGER NOT NULL,
    track_id BIGINT NOT NULL,
    class_name TEXT NOT NULL,
    confidence REAL,
    data BYTEA,  -- imagen en bytes
    centroid_x REAL NOT NULL,
    centroid_y REAL NOT NULL,
    width INTEGER NOT NULL DEFAULT 0,
    height INTEGER NOT NULL DEFAULT 0,
    aspect_ratio REAL NOT NULL DEFAULT 0.0,
    pixels INTEGER NOT NULL DEFAULT 0,
    processed BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Índices útiles
CREATE INDEX IF NOT EXISTS idx_objects_file ON objects(file);
CREATE INDEX IF NOT EXISTS idx_objects_processed ON objects(processed);
CREATE INDEX IF NOT EXISTS idx_objects_class_name ON objects(class_name);
CREATE INDEX IF NOT EXISTS idx_objects_camera_id ON objects(camera_id);




CREATE TABLE IF NOT EXISTS tracking (
    track_id BIGINT PRIMARY KEY,
    camera_id INTEGER,
    
    patente_raw TEXT,
    patente_norm TEXT,
    patente_conf_ocr REAL,
    patente_is_valid BOOLEAN,
    patente_fmt TEXT,
    whitelist_hit BOOLEAN,

    first_seen TIMESTAMP,
    last_seen TIMESTAMP,

    count_autosinescalera INTEGER,
    count_autoconescalera INTEGER,
    best_autosinescalera_conf REAL,
    best_autoconescalera_conf REAL,

    conescalera_x_inicio REAL,
    conescalera_y_inicio REAL,
    conescalera_x_fin REAL,
    conescalera_y_fin REAL,

    sinescalera_x_inicio REAL,
    sinescalera_y_inicio REAL,
    sinescalera_x_fin REAL,
    sinescalera_y_fin REAL,

    -- Imágenes de las mejores detecciones por clase
    img_patente BYTEA,
    img_parabrisas BYTEA,
    img_autosinescalera BYTEA,
    img_autoconescalera BYTEA,

    created_at TIMESTAMP DEFAULT NOW()
);

ALTER TABLE tracking
ADD COLUMN IF NOT EXISTS img_patente_thumb BYTEA,
ADD COLUMN IF NOT EXISTS img_parabrisas_thumb BYTEA,
ADD COLUMN IF NOT EXISTS img_autosinescalera_thumb BYTEA,
ADD COLUMN IF NOT EXISTS img_autoconescalera_thumb BYTEA;

DROP TABLE IF EXISTS events;

CREATE TABLE events (
    event_id BIGSERIAL PRIMARY KEY,
    track_id BIGINT UNIQUE NOT NULL,
    camera_id INTEGER NOT NULL,

    has_escalera BOOLEAN NOT NULL,
    direccion TEXT CHECK (direccion IN ('IN', 'OUT')),

    img_auto BYTEA NOT NULL,
    img_patente BYTEA NOT NULL,
    img_parabrisas BYTEA NOT NULL,

    img_auto_thumb BYTEA,          -- ✅ thumbnail
    img_patente_thumb BYTEA,       -- ✅
    img_parabrisas_thumb BYTEA,    -- ✅

    patente_norm TEXT,
    patente_is_valid BOOLEAN,

    event_timestamp TIMESTAMP NOT NULL,
    created_at TIMESTAMP DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS whitelist (
                plate TEXT PRIMARY KEY,
                nota TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );