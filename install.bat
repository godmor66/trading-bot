@echo off
echo ╔══════════════════════════════════════╗
echo ║  TRADING MASTER BOT — INSTALACION    ║
echo ╚══════════════════════════════════════╝
echo.

echo [1/3] Verificando Python...
python --version
if errorlevel 1 (
    echo ERROR: Python no encontrado. Instale Python 3.10+ desde python.org
    pause
    exit /b 1
)

echo.
echo [2/3] Instalando dependencias...
pip install -r requirements.txt

echo.
echo [3/3] Instalacion completada!
echo.
echo Para iniciar el bot ejecute: run.bat
echo.
pause
