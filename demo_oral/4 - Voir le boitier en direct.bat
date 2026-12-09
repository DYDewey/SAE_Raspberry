@echo off
chcp 65001 >nul
title BipClasse - Journal du boitier en direct
call "%~dp0reglages.bat"
echo Journal du boitier en direct (Ctrl+C pour quitter) :
echo   "Badge ... enregistre", "Cle USB de ... branchee", "Serveur INJOIGNABLE"...
echo.
ssh -o LogLevel=ERROR -t %PI% "journalctl -u pointage-boitier -f -n 15 -o cat"
pause
