@echo off
REM Abre EduMaster.ai en este equipo: la API sirve tambien la web en http://localhost:8000
cd /d "%~dp0apps\api"
REM Pone la base al dia antes de arrancar (si ya lo esta, no hace nada). Evita "no such column" tras integrar cambios.
echo Revisando la base de datos...
.venv\Scripts\python.exe -m alembic upgrade head
if errorlevel 1 (
  echo.
  echo No se pudo actualizar la base de datos. Revisa el mensaje de arriba o restaura el respaldo
  echo ^(docs/runbooks.md, runbook 5^). El sistema no se abrio.
  pause
  exit /b 1
)
start "" http://localhost:8000
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
pause
