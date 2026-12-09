@echo off
chcp 65001 >nul
title BipClasse - Retablir le serveur
net session >nul 2>&1 || (powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs" & exit /b)
netsh advfirewall firewall delete rule name="BipClasse demo - panne serveur" >nul 2>&1
echo RESEAU RETABLI : au plus tard 10 secondes apres, les badges gardes partent au serveur.
echo Rafraichissez la feuille d'emargement.
pause
