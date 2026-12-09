#!/bin/sh
# Lit prof.json sur une clé USB et l'affiche. Lancé par cle_usb.py via sudo
# (seule commande autorisée sans mot de passe, voir installer.sh).
# Usage : lire-cle-prof.sh sda1
# Sécurité : seulement une clé USB (pas le disque système), montée en lecture
# seule sans exécution possible, démontée aussitôt. Aucun programme de la clé n'est lancé.
set -eu
PERIPH="${1:-}"
POINT=/mnt/cle-prof

# Nom simple uniquement (sda, sda1...) : pas de chemin ni d'option
case "$PERIPH" in
    sd[a-z]|sd[a-z][0-9]|sd[a-z][0-9][0-9]) ;;
    *) echo "périphérique refusé : $PERIPH" >&2; exit 2 ;;
esac

# Doit être une clé USB...
EST_USB=0
for lien in /dev/disk/by-id/usb-*; do
    [ -e "$lien" ] && [ "$(readlink -f "$lien")" = "/dev/$PERIPH" ] && EST_USB=1
done
[ "$EST_USB" = 1 ] || { echo "pas une clé USB : $PERIPH" >&2; exit 2; }

# ... et pas le disque du système (Pi démarré sur un disque USB)
DISQUE=$(echo "$PERIPH" | sed 's/[0-9]*$//')
for systeme in / /boot /boot/firmware; do
    if findmnt -rno SOURCE "$systeme" 2>/dev/null | grep -q "^/dev/$DISQUE"; then
        echo "disque du système : $PERIPH" >&2; exit 2
    fi
done

# Clé déjà ouverte par le bureau du Raspberry (montage automatique dans /media) :
# on lit simplement le fichier là où elle est
DEJA=$(findmnt -rno TARGET "/dev/$PERIPH" 2>/dev/null | head -n 1 || true)
if [ -n "$DEJA" ]; then
    head -c 4096 "$DEJA/prof.json"
    exit 0
fi

mkdir -p "$POINT"
if ! mount -o ro,nosuid,nodev,noexec "/dev/$PERIPH" "$POINT" 2>/dev/null; then
    # Le bureau du Raspberry est sans doute en train d'ouvrir la clé au même moment :
    # on attend qu'il ait fini (5 s max) et on lit le fichier là où il l'a ouverte
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        sleep 0.5
        DEJA=$(findmnt -rno TARGET "/dev/$PERIPH" 2>/dev/null | head -n 1 || true)
        if [ -n "$DEJA" ]; then
            head -c 4096 "$DEJA/prof.json"
            exit 0
        fi
    done
    echo "clé illisible : $PERIPH" >&2
    exit 1
fi
trap 'umount "$POINT"' EXIT
# 4 Ko maximum : prof.json fait une centaine d'octets
head -c 4096 "$POINT/prof.json"
