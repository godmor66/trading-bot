#!/usr/bin/env bash
# =============================================================================
# setup_vps.sh — Configuración completa VPS Ubuntu 22.04 para Trading Master Bot
# Ejecutar como: bash setup_vps.sh
# =============================================================================
set -euo pipefail

BOT_DIR="/home/trader/TradingBot"
SERVICE_NAME="tradingbot"
PYTHON_VERSION="3.11"

echo "╔══════════════════════════════════════════╗"
echo "║  TRADING MASTER BOT — Setup VPS          ║"
echo "║  Ubuntu 22.04 | Python 3.11              ║"
echo "╚══════════════════════════════════════════╝"
echo ""

# ── 1. Actualizar sistema ──────────────────────────────────────────────────────
echo "[1/8] Actualizando sistema..."
sudo apt-get update -y
sudo apt-get upgrade -y
sudo apt-get install -y \
    python3.11 python3.11-venv python3.11-dev \
    python3-pip git curl wget ufw \
    build-essential libssl-dev libffi-dev \
    screen htop nano

# ── 2. Firewall (solo SSH necesario, Telegram es saliente) ────────────────────
echo "[2/8] Configurando firewall..."
sudo ufw allow OpenSSH
sudo ufw --force enable
echo "Firewall activo (solo SSH permitido entrante)"

# ── 3. Crear usuario trader si no existe ─────────────────────────────────────
echo "[3/8] Configurando usuario..."
if ! id "trader" &>/dev/null; then
    sudo useradd -m -s /bin/bash trader
    echo "Usuario 'trader' creado"
else
    echo "Usuario 'trader' ya existe"
fi

# ── 4. Crear directorio del bot ───────────────────────────────────────────────
echo "[4/8] Creando directorio del bot..."
sudo mkdir -p "$BOT_DIR"
sudo chown trader:trader "$BOT_DIR"
sudo chmod 755 "$BOT_DIR"

# ── 5. Crear entorno virtual Python ──────────────────────────────────────────
echo "[5/8] Creando entorno virtual Python 3.11..."
sudo -u trader python3.11 -m venv "$BOT_DIR/venv"

# ── 6. Instalar dependencias Python ──────────────────────────────────────────
echo "[6/8] Instalando dependencias Python..."
sudo -u trader "$BOT_DIR/venv/bin/pip" install --upgrade pip
sudo -u trader "$BOT_DIR/venv/bin/pip" install \
    "python-telegram-bot[job-queue]==20.7" \
    "yfinance>=1.2.0" \
    "pandas>=2.1.0" \
    "numpy>=1.26.0" \
    "feedparser>=6.0.11" \
    "requests>=2.31.0" \
    "pytz>=2024.1" \
    "APScheduler>=3.10.4" \
    "deep-translator>=1.11.4"

echo "Dependencias instaladas correctamente"

# ── 7. Zona horaria Colombia ──────────────────────────────────────────────────
echo "[7/8] Configurando zona horaria América/Bogotá..."
sudo timedatectl set-timezone America/Bogota
echo "Zona horaria: $(timedatectl | grep 'Time zone')"

# ── 8. Instalar y activar servicio systemd ────────────────────────────────────
echo "[8/8] Instalando servicio systemd..."
if [ -f "$BOT_DIR/bot.service" ]; then
    sudo cp "$BOT_DIR/bot.service" "/etc/systemd/system/$SERVICE_NAME.service"
    sudo systemctl daemon-reload
    sudo systemctl enable "$SERVICE_NAME"
    sudo systemctl start "$SERVICE_NAME"
    sleep 3
    echo ""
    echo "Estado del servicio:"
    sudo systemctl status "$SERVICE_NAME" --no-pager -l
else
    echo "ADVERTENCIA: bot.service no encontrado en $BOT_DIR"
    echo "Suba los archivos y ejecute:"
    echo "  sudo cp $BOT_DIR/bot.service /etc/systemd/system/$SERVICE_NAME.service"
    echo "  sudo systemctl daemon-reload && sudo systemctl enable $SERVICE_NAME"
    echo "  sudo systemctl start $SERVICE_NAME"
fi

echo ""
echo "╔══════════════════════════════════════════╗"
echo "║  ✅ SETUP COMPLETADO                     ║"
echo "╚══════════════════════════════════════════╝"
echo ""
echo "COMANDOS ÚTILES:"
echo "  Ver logs en vivo:  sudo journalctl -u $SERVICE_NAME -f"
echo "  Reiniciar bot:     sudo systemctl restart $SERVICE_NAME"
echo "  Detener bot:       sudo systemctl stop $SERVICE_NAME"
echo "  Estado:            sudo systemctl status $SERVICE_NAME"
echo "  Ver DB:            ls -lh $BOT_DIR/trading_bot.db"
echo ""
echo "Para subir archivos desde Windows, ejecute deploy.bat"
