#!/bin/bash
cd /srv/dashboard
if [ -f ".venv/bin/activate" ]; then
    source .venv/bin/activate
elif [ -f "/srv/.venv/bin/activate" ]; then
    source /srv/.venv/bin/activate
else
    echo "⚠️ No Virtual Environment found!"
fi
uvicorn main:app --reload --host 0.0.0.0 --port 8050