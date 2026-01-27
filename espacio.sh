#!/bin/bash

# --- CONFIGURACIÓN ---
DIR_PATH="/srv"
DB_NAME="escalera"

# Obtener fecha actual para el reporte
FECHA=$(date "+%Y-%m-%d %H:%M:%S")

echo "========================================"
echo "📊 REPORTE DE USO DE DISCO - $FECHA"
echo "========================================"

# --- 1. TAMAÑO DE LA CARPETA /srv ---
if [ -d "$DIR_PATH" ]; then
    DIR_SIZE=$(du -sh "$DIR_PATH" | awk '{print $1}')
    echo "📂 Carpeta $DIR_PATH:      $DIR_SIZE"
else
    echo "⚠️  Carpeta $DIR_PATH:      NO EXISTE"
fi

# --- 2. TAMAÑO DE LA BASE DE DATOS 'escalera' ---
if systemctl is-active --quiet postgresql; then
    # Consultamos directamente la base "escalera"
    DB_SIZE=$(sudo -u postgres psql -t -A -c "SELECT pg_size_pretty(pg_database_size('$DB_NAME'));" 2>/dev/null)

    if [ -n "$DB_SIZE" ]; then
        echo "🐘 Base de datos '$DB_NAME': $DB_SIZE"
    else
        echo "❌ Base de datos '$DB_NAME': NO ENCONTRADA (o error de permisos)"
    fi
else
    echo "❌ PostgreSQL:          SERVICIO DETENIDO"
fi

echo "========================================"
# --- EXTRA: ESPACIO LIBRE EN DISCO ---
# Muestra cuánto espacio libre queda en la partición raíz (/)
DISK_FREE=$(df -h / | awk 'NR==2 {print $4}')
echo "💾 Espacio libre en disco (/): $DISK_FREE"
echo "========================================"
