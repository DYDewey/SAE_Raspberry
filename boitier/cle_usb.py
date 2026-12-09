"""Clé USB du prof : branchée sur le boîtier, ses bips sont rattachés à SES cours.

La clé contient seulement un fichier prof.json (généré dans Professeurs > clé USB) :
    {"id_prof": 12, "nom": "Paul Martin", "jeton": "..."}
Aucun programme n'est lancé depuis la clé : le boîtier lit ce fichier, c'est tout.
Le jeton est vérifié par le serveur à la synchro (une fausse clé est ignorée).

Fonctionnement : toutes les secondes, on regarde les clés USB branchées
(/dev/disk/by-id/usb-*). Clé nouvelle -> montage en lecture seule, lecture de
prof.json, démontage tout de suite (on peut l'arracher sans risque).
Le prof reste celui du boîtier APRÈS le retrait de la clé, jusqu'à ce qu'une autre
clé soit branchée (il est gardé dans la base locale : survit à un redémarrage).
"""
import json
import logging
import subprocess
import threading
from pathlib import Path

import config

log = logging.getLogger("cle_usb")

DISQUES = Path("/dev/disk/by-id")
ESSAIS_CLE = 5                    # essais de lecture (1 par seconde) avant la LED rouge


def lire_fichier_prof(chemin: Path):
    """Contenu de prof.json, ou None s'il est absent ou mal formé."""
    try:
        return analyser_prof(Path(chemin).read_text(encoding="utf-8"))
    except OSError:
        return None


def analyser_prof(texte: str):
    """Texte de prof.json -> {"id_prof", "nom", "jeton"}, ou None s'il est mal formé."""
    try:
        donnees = json.loads(texte)
        if donnees.get("mode") == "sae":                     # clé SAE (pas un prof)
            jeton = str(donnees["jeton"])[:64]
            return {"mode": "sae", "nom": "SAE", "jeton": jeton} if jeton else None
        prof = {"id_prof": int(donnees["id_prof"]), "nom": str(donnees.get("nom", ""))[:128],
                "jeton": str(donnees["jeton"])[:64], "secretaire": donnees.get("secretaire") is True}
    except (ValueError, KeyError, TypeError):
        return None
    return prof if prof["id_prof"] > 0 and prof["jeton"] else None


def cles_branchees() -> set:
    """Partitions des clés USB branchées (ou la clé entière si elle n'a pas de partition)."""
    if not DISQUES.exists():
        return set()
    liens = [p for p in DISQUES.glob("usb-*")]
    parties = {p for p in liens if "-part" in p.name}
    disques_avec_partition = {p.name.split("-part")[0] for p in parties}
    return parties | {p for p in liens if "-part" not in p.name and p.name not in disques_avec_partition}


def lire_cle(lien: Path):
    """Lit prof.json via lire-cle-prof.sh (installé par installer.sh : seule commande
    autorisée en sudo ; il vérifie que c'est une clé USB, la monte en lecture seule
    et la démonte aussitôt)."""
    try:
        r = subprocess.run(["sudo", "-n", config.CLE_USB_LECTEUR, lien.resolve().name],
                           check=True, capture_output=True, timeout=15)
    except (subprocess.SubprocessError, OSError) as e:
        log.warning("Clé USB %s illisible (%s)", lien.name, e)
        return None
    return analyser_prof(r.stdout.decode("utf-8", "replace"))


class SurveillanceCle(threading.Thread):
    """Thread qui tient à jour `prof` (dict ou None) selon la clé branchée."""

    def __init__(self, signaux, stockage=None, intervalle: float = 1.0):
        super().__init__(daemon=True, name="cle_usb")
        self.signaux = signaux
        self.stockage = stockage          # pour retrouver le prof après un redémarrage
        self.intervalle = intervalle
        self.prof = None
        if stockage and stockage.lire_info("prof_cle"):
            self.prof = json.loads(stockage.lire_info("prof_cle"))
            log.info("Prof de la dernière clé USB : %s", self.prof["nom"])
        self.vues = set()
        self.essais = {}                  # clé illisible -> nombre d'essais (le bureau l'ouvre peut-être)
        self.arret = threading.Event()

    @property
    def secretaire(self) -> bool:
        """Clé du secrétariat active : le boîtier sert à enregistrer les cartes."""
        return bool(self.prof and self.prof.get("secretaire"))

    def cle_active(self):
        """Annoncée au serveur à chaque synchro (None : aucune clé)."""
        prof = self.prof
        if not prof:
            return None
        if prof.get("mode") == "sae":
            return {"mode": "sae", "jeton": prof["jeton"]}
        return {"id_prof": prof["id_prof"], "jeton": prof["jeton"]}

    def champs_pointage(self) -> dict:
        """À ajouter à chaque bip : le prof de la clé branchée, ou rien."""
        prof = self.prof
        if not prof:
            return {}
        if prof.get("mode") == "sae":
            return {"mode": "sae", "jeton_cle": prof["jeton"]}
        return {"id_prof": prof["id_prof"], "jeton_cle": prof["jeton"]}

    def verifier(self):
        """Un tour de surveillance (appelé toutes les secondes)."""
        if config.CLE_USB_SIMULEE:                    # PC de test : un dossier joue le rôle de la clé
            dossier = Path(config.CLE_USB_SIMULEE)
            branchees = {dossier} if (dossier / "prof.json").exists() else set()
            lire = lambda d: lire_fichier_prof(d / "prof.json")
        else:
            branchees, lire = cles_branchees(), lire_cle

        if self.vues - branchees:
            log.info("Clé USB retirée : le boîtier reste au prof %s",
                     self.prof["nom"] if self.prof else "attitré")
            self.signaux.cle_retiree()
        # Une clé peut avoir plusieurs partitions : on cherche prof.json sur chacune,
        # et une seule LED (verte ou rouge) par clé
        nouvelles = {}
        for partition in sorted(branchees - self.vues):
            nouvelles.setdefault(partition.name.split("-part")[0], []).append(partition)
        en_attente = set()
        for nom_cle, partitions in nouvelles.items():
            prof = next((p for p in map(lire, partitions) if p), None)
            if not prof and self.essais.get(nom_cle, 0) < ESSAIS_CLE - 1:
                # Juste après le branchement, le bureau du Raspberry ouvre souvent la clé
                # en même temps que nous : on réessaie à la seconde suivante
                self.essais[nom_cle] = self.essais.get(nom_cle, 0) + 1
                en_attente.update(partitions)
                continue
            self.essais.pop(nom_cle, None)
            if prof:
                self.prof = prof
                if self.stockage:
                    self.stockage.ecrire_info("prof_cle", json.dumps(prof))
                if prof.get("mode") == "sae":
                    log.info("Clé SAE branchée : boîtier en mode SAE")
                else:
                    log.info("Clé USB de %s branchée : les bips vont maintenant à ses cours", prof["nom"])
                self.signaux.cle_lue()
            else:
                log.warning("Clé USB %s sans fichier prof.json valide à la racine : ignorée", nom_cle)
                self.signaux.erreur()
        self.vues = branchees - en_attente

    def run(self):
        while not self.arret.wait(self.intervalle):
            try:
                self.verifier()
            except Exception:
                log.exception("Surveillance de la clé USB")

    def arreter(self):
        self.arret.set()
