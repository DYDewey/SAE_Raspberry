#!/bin/bash
# Installation du boîtier sur le Raspberry Pi :  bash installer.sh
# - crée l'environnement Python et installe les bibliothèques
# - installe le service qui lance le boîtier au démarrage
set -e
DOSSIER="$(cd "$(dirname "$0")" && pwd)"
UTILISATEUR="$(whoami)"
cd "$DOSSIER"

echo "== Vérification du SPI (lecteur NFC)"
if ! ls /dev/spidev0.0 >/dev/null 2>&1; then
    echo "Le SPI n'est pas activé : sudo raspi-config > Interface Options > SPI > Oui, puis redémarrer."
    exit 1
fi

echo "== Environnement Python"
python3 -m venv --system-site-packages venv
venv/bin/pip install --upgrade pip -q
venv/bin/pip install -r requirements.txt -q

if [ ! -f .env ]; then
    # Modèle du .env (aucun .env n'est dans le dépôt)
    cat > .env <<'FIN'
# Adresse du serveur (IP du PC qui lance uvicorn, port 8000)
SERVEUR_URL=http://IP_DU_PC:8000
# Identifiant et token du boîtier : Configuration > Boîtiers de pointage sur le site
DEVICE_ID=RPI-001
API_TOKEN=
# Secondes entre deux synchronisations
INTERVALLE_SYNCHRO=10
# Délai (s) avant qu'une même carte puisse repasser
ANTI_REBOND_S=60
# 0 sur le boîtier d'accueil (enregistrement des nouvelles cartes)
CONTROLE_CARTES=1
BUZZER_INVERSE=1
FIN
    echo "!! Fichier .env créé : complétez SERVEUR_URL, DEVICE_ID et API_TOKEN (nano .env)"
fi

# Un service par dossier : boitier -> pointage-boitier, boitier_acceuil -> pointage-boitier_acceuil
SERVICE="pointage-$(basename "$DOSSIER")"

echo "== LED rouge allumée pendant le démarrage du Raspberry"
CONFIG=/boot/firmware/config.txt
[ -f "$CONFIG" ] || CONFIG=/boot/config.txt
if ! grep -q "^gpio=22=op,dh" "$CONFIG"; then
    printf '\n# Boitier de pointage : LED rouge (GPIO 22) allumee pendant le boot\ngpio=22=op,dh\n' | sudo tee -a "$CONFIG" >/dev/null
fi

echo "== Clé USB du prof : seul lire-cle-prof est autorisé sans mot de passe"
# Copie appartenant à root : le compte du boîtier ne peut pas la modifier
sudo install -o root -g root -m 0755 lire-cle-prof.sh /usr/local/bin/lire-cle-prof
REGLE=/etc/sudoers.d/pointage-cle-usb
printf '%s ALL=(root) NOPASSWD: /usr/local/bin/lire-cle-prof\n' "$UTILISATEUR" \
    | sudo tee "$REGLE.tmp" >/dev/null
if sudo visudo -cf "$REGLE.tmp" >/dev/null; then
    sudo install -m 0440 "$REGLE.tmp" "$REGLE"
fi
sudo rm -f "$REGLE.tmp"

echo "== Service au démarrage ($SERVICE)"
sed -e "s#/home/pi/boitier#$DOSSIER#g" -e "s#User=pi#User=$UTILISATEUR#" pointage-boitier.service \
    | sudo tee "/etc/systemd/system/$SERVICE.service" >/dev/null
sudo usermod -aG gpio,spi "$UTILISATEUR"
sudo systemctl daemon-reload

# Un seul lecteur NFC par Raspberry : on arrête les autres boîtiers installés sur ce Pi
for autre in $(systemctl list-unit-files 'pointage-*.service' --no-legend | awk '{print $1}'); do
    if [ "$autre" != "$SERVICE.service" ]; then
        echo "   arrêt de $autre (un seul boîtier actif à la fois)"
        sudo systemctl disable --now "$autre" >/dev/null 2>&1 || true
    fi
done
sudo systemctl enable --now "$SERVICE"

echo
echo "Installation terminée : $SERVICE est lancé et démarrera tout seul."
echo "  Voir le journal   : journalctl -u $SERVICE -f"
echo "  Redémarrer        : sudo systemctl restart $SERVICE"
echo "  Arrêter           : sudo systemctl stop $SERVICE"
echo "  Changer de mode   : bash installer.sh dans l'autre dossier"
