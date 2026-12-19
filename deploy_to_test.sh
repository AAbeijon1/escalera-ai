#!/bin/bash
set -e

REMOTE_USER="${REMOTE_USER:-root}"
REMOTE_HOST="${REMOTE_HOST:?Definir REMOTE_HOST (host de testing)}"
REMOTE_PASS="${REMOTE_PASS:?Definir REMOTE_PASS (password de testing)}"
REMOTE_DIR="${REMOTE_DIR:-/srv/dashboard/}"

echo "🚀 Deploying to Testing Server ($REMOTE_HOST)..."

# 1. Sync Code (Excluding heavy data)
# We use sshpass for password auth (since we installed it)
sshpass -p "$REMOTE_PASS" rsync -av --progress --delete \
    --exclude 'capture/' \
    --exclude 'static/evidence/' \
    --exclude 'static/download/' \
    --exclude 'static/reports/' \
    --exclude '__pycache__' \
    --exclude '.git/' \
    --exclude '.venv/' \
    --exclude '*.mp4' \
    --exclude '*.jpg' \
    --exclude '*.png' \
    --exclude 'venv/' \
    /srv/dashboard/ $REMOTE_USER@$REMOTE_HOST:$REMOTE_DIR

echo "✅ Code Synced."

# 2. Run Remote Commands to Setup & Restart
echo "🔧 Configuring Remote Server..."

sshpass -p "$REMOTE_PASS" ssh $REMOTE_USER@$REMOTE_HOST << EOF
    set -e
    cd $REMOTE_DIR
    
    # Check python env
    if [ ! -d ".venv" ]; then
        echo "Creating venv..."
        python3 -m venv .venv
    fi
    
    echo "Installing Dependencies..."
    source .venv/bin/activate
    pip install -r requirements.txt
    
    echo "Restarting Service..."
    systemctl restart escalera-dashboard.service
    
    echo "Checking Status..."
    systemctl status escalera-dashboard.service --no-pager
EOF

echo "🎉 Deployment Complete!"
