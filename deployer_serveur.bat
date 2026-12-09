@echo off
rem Deploiement du serveur de pointage (Windows) : base PostgreSQL + site.
rem A lancer depuis le dossier SAE_Backend. Prerequis : Python 3.11+, Docker Desktop lance, fichier .env rempli.
cd /d "%~dp0"

if not exist .env (
    copy .env.example .env >nul
    echo Fichier .env cree depuis .env.example : remplis-le puis relance ce script.
    notepad .env
    exit /b 1
)

echo [1/4] Demarrage de la base PostgreSQL (Docker)...
docker compose up -d || (echo Docker ne repond pas : lance Docker Desktop. & exit /b 1)

echo [2/4] Environnement Python...
if not exist venv\Scripts\python.exe python -m venv venv
venv\Scripts\python.exe -m pip install -q -r requirements.txt || exit /b 1

echo [3/4] Attente de la base...
:attente
docker exec sae_postgres_neuf pg_isready -q || (timeout /t 2 >nul & goto attente)

echo [4/4] Serveur sur http://localhost:8000 (les tables sont creees au demarrage). Ctrl+C pour arreter.
venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000
