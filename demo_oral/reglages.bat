@echo off
rem ===== Reglages de la demo de l'oral : A ADAPTER ICI =====
rem Adresse du Raspberry (ssh). Par defaut son nom sur le reseau.
rem Pour mettre une IP, creer reglages_local.bat (ignore par git) avec : set PI=pi@ADRESSE_IP
set PI=pi@raspberrypi.local
rem Numero du prof dont la cle USB sert a la demo (numero devant son dossier dans cles_usb)
set PROF_DEMO=1
rem Identifiant du boitier de la demo (Configuration > Boitiers)
set BOITIER=RPI-001
if exist "%~dp0reglages_local.bat" call "%~dp0reglages_local.bat"
