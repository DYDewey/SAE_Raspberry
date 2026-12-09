# Lancé sur le Raspberry par "1 - Preparer la demo.bat" : oublie la dernière clé USB
# (le boîtier repart sans prof) puis redémarre le programme du boîtier.
cd ~/Documents/sae_client/boitier 2>/dev/null || cd ~/boitier || exit 1
venv/bin/python - <<'FIN'
import sqlite3
c = sqlite3.connect("pointages.db")
c.execute("DELETE FROM infos WHERE cle = 'prof_cle'")
c.commit()
FIN
sudo systemctl restart pointage-boitier
sleep 5
echo "    Boitier : $(systemctl is-active pointage-boitier)"
