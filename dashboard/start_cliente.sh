#!/bin/bash
cd /srv/dashboard
if [ -f ".venv/bin/activate" ]; then
    source .venv/bin/activate
elif [ -f "/srv/.venv/bin/activate" ]; then
    source /srv/.venv/bin/activate
else
    echo "⚠️ No Virtual Environment found!"
fi

export PYTHONIOENCODING=utf-8
export LANG=C.UTF-8
export LC_ALL=C.UTF-8
# -----------------------------------------------

# CAMBIO AQUÍ: de 'main2:app' a 'app.main:app'
uvicorn app.main:app --reload --host 0.0.0.0 --port 8051