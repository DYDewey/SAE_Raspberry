@echo off
chcp 65001 >nul
title BipClasse - Panne reseau
rem Bloque le port 8000 dans le pare-feu : le Raspberry ne joint plus le serveur
rem (sans couper le Wi-Fi ni le SSH). Le site reste visible sur ce PC.
net session >nul 2>&1 || (powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs" & exit /b)
netsh advfirewall firewall add rule name="BipClasse demo - panne serveur" dir=in action=block protocol=TCP localport=8000 >nul
echo PANNE SIMULEE : le boitier ne joint plus le serveur.
echo La LED bleue va clignoter. Les badges sont gardes sur le boitier.
echo Pour retablir : "3 - Retablir le serveur.bat"
pause
