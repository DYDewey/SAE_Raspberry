# Démo de l'oral : fichiers à double-cliquer

Réglages (prof de la clé de démo, boîtier) : `reglages.bat`. Le Raspberry est joint par son nom `raspberrypi.local` ; pour une IP, créer `reglages_local.bat` (ignoré par git) avec `set PI=pi@ADRESSE_IP`.

| Fichier | Quand | Ce qu'il fait |
|---|---|---|
| `1 - Preparer la demo.bat` | 10 min avant l'oral, **clé USB retirée du Pi** | Lance Docker et le serveur, fait oublier au Pi sa dernière clé, remet le boîtier à zéro (aucun prof, ni SAE ni accueil), crée un cours **en cours** pour le prof de la clé de démo et un cours **passé sans badge** (hier 10h), vérifie que le boîtier est en ligne, ouvre Configuration et la feuille d'émargement. |
| `2 - Couper le serveur (panne reseau).bat` | Partie 3.3 | Bloque le port 8000 dans le pare-feu (demande les droits admin) : le Pi ne joint plus le serveur, sans couper le Wi-Fi ni le SSH. Le site reste visible sur le PC. |
| `3 - Retablir le serveur.bat` | Partie 3.3 | Enlève le blocage : les badges gardés partent dans les 10 s. |
| `4 - Voir le boitier en direct.bat` | Pendant toute la démo | Journal du Pi en direct (clé reconnue, badge enregistré, serveur injoignable). |

Relancer `1 - Preparer la demo.bat` remplace les cours de démo (`demo-oral-...`) sans les doubler.
