@echo off
chcp 65001 >nul
title BipClasse - Preparer la demo
call "%~dp0reglages.bat"
cd /d "%~dp0.."

echo AVANT DE CONTINUER : retirez toute cle USB du Raspberry.
echo (sinon le boitier la relit au redemarrage et se regle dessus)
pause

echo [1/5] Base de donnees (Docker)...
docker info >nul 2>&1
if errorlevel 1 (
    echo     Demarrage de Docker Desktop...
    start "" "C:\Program Files\Docker\Docker\Docker Desktop.exe"
)
:attente_docker
docker info >nul 2>&1 || ("%SystemRoot%\System32\timeout.exe" /t 3 >nul & goto attente_docker)
docker compose up -d >nul
:attente_base
docker exec sae_postgres_neuf pg_isready -q || ("%SystemRoot%\System32\timeout.exe" /t 2 >nul & goto attente_base)
echo     OK

echo [2/5] Serveur web...
curl -s -m 2 http://localhost:8000/api/v1/status >nul 2>&1
if errorlevel 1 (
    start "Serveur BipClasse (ne pas fermer)" cmd /k venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000
)
:attente_serveur
curl -s -m 2 http://localhost:8000/api/v1/status >nul 2>&1 || ("%SystemRoot%\System32\timeout.exe" /t 2 >nul & goto attente_serveur)
echo     OK : http://localhost:8000

echo [3/5] Raspberry : oubli de la derniere cle USB et redemarrage du boitier...
ssh -o LogLevel=ERROR -o ConnectTimeout=8 %PI% "bash -s" < "%~dp0remettre_pi_a_zero.sh"
if errorlevel 1 echo     !! Raspberry injoignable en SSH : verifier qu'il est allume et sur le meme reseau (reglages.bat).

echo [4/5] Boitier remis a zero + cours de demo...
venv\Scripts\python.exe -m outils.preparer_demo --prof %PROF_DEMO% --boitier %BOITIER%
if errorlevel 1 goto fin

echo [5/5] Le boitier est-il en ligne ?
"%SystemRoot%\System32\timeout.exe" /t 15 >nul
venv\Scripts\python.exe -c "from database import SessionLocal; import models; from services.temps import maintenant_paris; from datetime import timedelta; b=SessionLocal().get(models.BoitierDB,'%BOITIER%'); ok=b.derniere_synchro and b.derniere_synchro > maintenant_paris()-timedelta(seconds=30); print('     OK : boitier en ligne' if ok else '     !! Boitier hors ligne : verifier la LED bleue et le reseau')"

echo.
echo Pret. Branchez la cle USB du prof pendant la demo : le prof apparait dans Configuration.
:fin
pause
