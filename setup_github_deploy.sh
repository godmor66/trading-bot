#!/usr/bin/env bash
# =============================================================================
# setup_github_deploy.sh — Configura el VPS para recibir deploys desde GitHub
# Ejecutar UNA SOLA VEZ en el VPS:  bash setup_github_deploy.sh TU_USUARIO TU_REPO
# Ejemplo: bash setup_github_deploy.sh MiUsuario trading-bot
# =============================================================================
set -euo pipefail

GITHUB_USER="${1:-}"
GITHUB_REPO="${2:-TradingBot}"
BOT_DIR="/home/ubuntu/TradingBot"
BOT_TOKEN="${3:-}"  # Opcional: pasar el token como 3er argumento

if [ -z "$GITHUB_USER" ]; then
    echo "Uso: bash setup_github_deploy.sh GITHUB_USER GITHUB_REPO [BOT_TOKEN]"
    exit 1
fi

echo "╔══════════════════════════════════════════╗"
echo "║  Setup GitHub Actions Deploy — VPS       ║"
echo "╚══════════════════════════════════════════╝"
echo ""

# ── 1. Instalar dependencias base ─────────────────────────────────────────────
echo "[1/6] Instalando git y dependencias..."
sudo apt-get update -q
sudo apt-get install -y -q git python3 python3-pip python3-venv python3-dev build-essential

# ── 2. Clonar repositorio desde GitHub ───────────────────────────────────────
echo "[2/6] Clonando repositorio de GitHub..."
if [ -d "$BOT_DIR/.git" ]; then
    echo "  Repositorio ya existe — haciendo git pull..."
    cd "$BOT_DIR"
    git pull origin main
else
    sudo rm -rf "$BOT_DIR"
    git clone "https://github.com/${GITHUB_USER}/${GITHUB_REPO}.git" "$BOT_DIR"
    sudo chown -R ubuntu:ubuntu "$BOT_DIR"
fi

cd "$BOT_DIR"

# ── 3. Crear .env con el BOT_TOKEN ───────────────────────────────────────────
echo "[3/6] Configurando variables de entorno..."
if [ -n "$BOT_TOKEN" ]; then
    echo "BOT_TOKEN=${BOT_TOKEN}" > "$BOT_DIR/.env"
    chmod 600 "$BOT_DIR/.env"
    echo "  .env creado con BOT_TOKEN"
elif [ ! -f "$BOT_DIR/.env" ]; then
    echo ""
    echo "  IMPORTANTE: Crea el archivo .env manualmente:"
    echo "    echo 'BOT_TOKEN=TU_TOKEN_AQUI' > $BOT_DIR/.env"
    echo "    chmod 600 $BOT_DIR/.env"
    echo ""
fi

# ── 4. Entorno virtual Python ─────────────────────────────────────────────────
echo "[4/6] Creando entorno virtual Python..."
if [ ! -d "$BOT_DIR/venv" ]; then
    python3 -m venv "$BOT_DIR/venv"
fi
"$BOT_DIR/venv/bin/pip" install --upgrade pip -q
"$BOT_DIR/venv/bin/pip" install -q -r "$BOT_DIR/requirements.txt"
echo "  Dependencias instaladas OK"

# ── 5. Configurar sudo sin contraseña para systemctl (solo tradingbot) ────────
echo "[5/6] Configurando sudo para GitHub Actions..."
SUDOERS_LINE="ubuntu ALL=(ALL) NOPASSWD: /bin/systemctl restart tradingbot, /bin/systemctl status tradingbot, /bin/journalctl -u tradingbot *"
echo "$SUDOERS_LINE" | sudo tee /etc/sudoers.d/tradingbot-deploy > /dev/null
sudo chmod 440 /etc/sudoers.d/tradingbot-deploy
echo "  sudo configurado (solo comandos del bot)"

# ── 6. Instalar y activar servicio systemd ────────────────────────────────────
echo "[6/6] Instalando servicio systemd..."
sudo cp "$BOT_DIR/bot.service" /etc/systemd/system/tradingbot.service
sudo systemctl daemon-reload
sudo systemctl enable tradingbot
sudo systemctl restart tradingbot
sleep 4

echo ""
echo "Estado del servicio:"
sudo systemctl status tradingbot --no-pager -l | tail -20

echo ""
echo "╔══════════════════════════════════════════╗"
echo "║  ✅ VPS listo para GitHub Actions        ║"
echo "╚══════════════════════════════════════════╝"
echo ""
echo "SIGUIENTE PASO:"
echo "  En GitHub → Settings → Secrets → Actions, agrega:"
echo "    VPS_HOST    = $(curl -s ifconfig.me 2>/dev/null || echo 'TU_IP_PUBLICA')"
echo "    SSH_PRIVATE_KEY = (contenido de ~/.ssh/id_rsa en Windows)"
echo ""
echo "Ver logs: sudo journalctl -u tradingbot -f"
