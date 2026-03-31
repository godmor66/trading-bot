@echo off
REM =============================================================================
REM  deploy.bat — Sube Trading Master Bot a Oracle Cloud Free Tier
REM  Usuario Ubuntu: ubuntu | Clave: C:\Users\Doc\.ssh\id_rsa
REM
REM  UNICO PASO: Edite VPS_HOST con la IP de su instancia Oracle Cloud
REM =============================================================================
setlocal EnableDelayedExpansion

:: ─── UNICO VALOR A EDITAR ─────────────────────────────────────────────────────
SET VPS_HOST=INGRESE_IP_AQUI
:: ─────────────────────────────────────────────────────────────────────────────

SET VPS_USER=ubuntu
SET VPS_PATH=/home/ubuntu/TradingBot
SET SSH_KEY=C:\Users\Doc\.ssh\id_rsa
SET BOT_DIR=C:\Users\Doc\TradingBot

cls
echo.
echo  ╔══════════════════════════════════════════════╗
echo  ║   TRADING MASTER BOT — Deploy Oracle Cloud   ║
echo  ╚══════════════════════════════════════════════╝
echo.

IF "%VPS_HOST%"=="INGRESE_IP_AQUI" (
    echo  ERROR: Edite este archivo y cambie INGRESE_IP_AQUI
    echo  por la IP publica de su instancia Oracle Cloud.
    echo.
    echo  Abra deploy.bat con Bloc de Notas y edite la linea:
    echo    SET VPS_HOST=INGRESE_IP_AQUI
    echo.
    pause
    exit /b 1
)

echo  Destino: %VPS_USER%@%VPS_HOST%:%VPS_PATH%
echo  Clave:   %SSH_KEY%
echo.

echo [1/6] Verificando conexion SSH con Oracle Cloud...
ssh -i "%SSH_KEY%" -o ConnectTimeout=15 -o StrictHostKeyChecking=no ^
    -o BatchMode=yes ^
    %VPS_USER%@%VPS_HOST% "echo 'OK: Conexion establecida'"
IF ERRORLEVEL 1 (
    echo.
    echo  ERROR de conexion. Verifique:
    echo  - La IP es correcta y la instancia esta corriendo
    echo  - El puerto 22 esta abierto en Security List de Oracle
    echo  - La clave SSH coincide con la registrada al crear la instancia
    pause
    exit /b 1
)

echo.
echo [2/6] Creando directorio en VPS...
ssh -i "%SSH_KEY%" -o StrictHostKeyChecking=no %VPS_USER%@%VPS_HOST% ^
    "mkdir -p %VPS_PATH% && echo 'Directorio listo'"

echo.
echo [3/6] Subiendo archivos Python del bot...
scp -i "%SSH_KEY%" -o StrictHostKeyChecking=no ^
    "%BOT_DIR%\bot.py" ^
    "%BOT_DIR%\config.py" ^
    "%BOT_DIR%\market_data.py" ^
    "%BOT_DIR%\market_regime.py" ^
    "%BOT_DIR%\news_fetcher.py" ^
    "%BOT_DIR%\signals.py" ^
    "%BOT_DIR%\database.py" ^
    "%BOT_DIR%\requirements.txt" ^
    "%BOT_DIR%\bot.service" ^
    "%BOT_DIR%\setup_vps.sh" ^
    %VPS_USER%@%VPS_HOST%:%VPS_PATH%/

IF ERRORLEVEL 1 (
    echo  ERROR al subir archivos.
    pause
    exit /b 1
)

REM Subir subscribers.json si existe
IF EXIST "%BOT_DIR%\subscribers.json" (
    echo   Migrando suscriptores...
    scp -i "%SSH_KEY%" -o StrictHostKeyChecking=no ^
        "%BOT_DIR%\subscribers.json" ^
        %VPS_USER%@%VPS_HOST%:%VPS_PATH%/
)

echo.
echo [4/6] Instalando dependencias en Oracle Cloud...
ssh -i "%SSH_KEY%" -o StrictHostKeyChecking=no %VPS_USER%@%VPS_HOST% "bash -s" <<'REMOTE'
sudo apt-get update -y -q
sudo apt-get install -y -q python3 python3-pip python3-venv python3-dev build-essential
cd /home/ubuntu/TradingBot
python3 -m venv venv 2>/dev/null || true
./venv/bin/pip install --upgrade pip -q
./venv/bin/pip install -q \
    "python-telegram-bot[job-queue]==20.7" \
    "yfinance>=1.2.0" \
    "pandas>=2.1.0" \
    "numpy>=1.26.0" \
    "feedparser>=6.0.11" \
    "requests>=2.31.0" \
    "pytz>=2024.1" \
    "APScheduler>=3.10.4" \
    "deep-translator>=1.11.4"
echo "Dependencias instaladas OK"
REMOTE

echo.
echo [5/6] Configurando servicio systemd para auto-inicio...
ssh -i "%SSH_KEY%" -o StrictHostKeyChecking=no %VPS_USER%@%VPS_HOST% "bash -s" <<'REMOTE'
# Adaptar bot.service para usuario ubuntu
sed 's/User=trader/User=ubuntu/g; s/Group=trader/Group=ubuntu/g; s|/home/trader|/home/ubuntu|g' \
    /home/ubuntu/TradingBot/bot.service | sudo tee /etc/systemd/system/tradingbot.service > /dev/null
sudo systemctl daemon-reload
sudo systemctl enable tradingbot
sudo systemctl restart tradingbot
sleep 3
sudo systemctl status tradingbot --no-pager -l
REMOTE

echo.
echo [6/6] Verificando logs del bot...
timeout /t 3 /nobreak > nul
ssh -i "%SSH_KEY%" -o StrictHostKeyChecking=no %VPS_USER%@%VPS_HOST% ^
    "sudo journalctl -u tradingbot -n 20 --no-pager"

echo.
echo  ╔══════════════════════════════════════════════╗
echo  ║   Bot desplegado y corriendo en Oracle Cloud  ║
echo  ║   Se reinicia automaticamente si se cae       ║
echo  ╚══════════════════════════════════════════════╝
echo.
echo  Ver logs en vivo:
echo    ssh -i %SSH_KEY% %VPS_USER%@%VPS_HOST% "sudo journalctl -u tradingbot -f"
echo.
pause
