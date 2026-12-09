"""Base SQLite locale : chaque bip y est écrit AVANT tout envoi réseau.
Ainsi rien n'est perdu si le Wi-Fi tombe ou si le serveur est éteint."""
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta, timezone


class Stockage:
    def __init__(self, chemin: str):
        # check_same_thread=False + verrou : la lecture et la synchro tournent dans deux threads
        self.conn = sqlite3.connect(chemin, check_same_thread=False)
        self.verrou = threading.Lock()
        with self.verrou:
            self.conn.execute("PRAGMA journal_mode=WAL")      # résiste mieux aux coupures de courant
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS pointages (
                    uuid      TEXT PRIMARY KEY,
                    nfc_uid   TEXT NOT NULL,
                    timestamp TEXT NOT NULL,            -- ISO 8601 en UTC
                    synced    INTEGER NOT NULL DEFAULT 0
                )""")
            # Prof de la clé USB branchée au moment du bip (ajouté après coup : migration)
            colonnes = {c[1] for c in self.conn.execute("PRAGMA table_info(pointages)")}
            if "id_prof" not in colonnes:
                self.conn.execute("ALTER TABLE pointages ADD COLUMN id_prof INTEGER")
                self.conn.execute("ALTER TABLE pointages ADD COLUMN jeton_cle TEXT")
            if "mode" not in colonnes:
                self.conn.execute("ALTER TABLE pointages ADD COLUMN mode TEXT")      # "sae" : clé SAE
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_synced ON pointages(synced)")
            # Copie locale des cartes associées à un étudiant (envoyée par le serveur à chaque synchro)
            self.conn.execute("CREATE TABLE IF NOT EXISTS cartes_connues (nfc_uid TEXT PRIMARY KEY)")
            self.conn.execute("CREATE TABLE IF NOT EXISTS infos (cle TEXT PRIMARY KEY, valeur TEXT)")
            self.conn.commit()
            self.liste_recue = self.conn.execute(
                "SELECT 1 FROM infos WHERE cle = 'cartes_recues'").fetchone() is not None
            self.cartes = {u for (u,) in self.conn.execute("SELECT nfc_uid FROM cartes_connues")}

    def ajouter(self, nfc_uid: str, cle: dict = None) -> dict:
        """Enregistre un bip (UUID v4 + heure UTC) avec synced = 0.
        cle : {"id_prof", "jeton_cle"} si la clé USB d'un prof est branchée."""
        pointage = {
            "uuid": str(uuid.uuid4()),
            "nfc_uid": nfc_uid,
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            **(cle or {}),
        }
        with self.verrou:
            self.conn.execute("INSERT INTO pointages (uuid, nfc_uid, timestamp, id_prof, jeton_cle, mode) "
                              "VALUES (?, ?, ?, ?, ?, ?)",
                              (pointage["uuid"], pointage["nfc_uid"], pointage["timestamp"],
                               pointage.get("id_prof"), pointage.get("jeton_cle"), pointage.get("mode")))
            self.conn.commit()
        return pointage

    def lire_info(self, cle: str):
        with self.verrou:
            ligne = self.conn.execute("SELECT valeur FROM infos WHERE cle = ?", (cle,)).fetchone()
        return ligne[0] if ligne else None

    def ecrire_info(self, cle: str, valeur: str):
        with self.verrou:
            self.conn.execute("INSERT OR REPLACE INTO infos (cle, valeur) VALUES (?, ?)", (cle, valeur))
            self.conn.commit()

    def remplacer_cartes(self, uids: list):
        """Remplace la liste locale des cartes connues (seulement si elle a changé)."""
        nouvelles = set(uids)
        if self.liste_recue and nouvelles == self.cartes:
            return
        with self.verrou:
            self.conn.execute("DELETE FROM cartes_connues")
            self.conn.executemany("INSERT INTO cartes_connues (nfc_uid) VALUES (?)", [(u,) for u in nouvelles])
            self.conn.execute("INSERT OR REPLACE INTO infos (cle, valeur) VALUES ('cartes_recues', '1')")
            self.conn.commit()
        self.cartes, self.liste_recue = nouvelles, True

    def carte_connue(self, nfc_uid: str):
        """True / False, ou None si le boîtier n'a encore jamais reçu la liste du serveur
        (premier démarrage sans réseau) : on ne peut pas savoir, on ne bloque pas."""
        if not self.liste_recue:
            return None
        return nfc_uid in self.cartes

    def a_envoyer(self, limite: int) -> list:
        with self.verrou:
            lignes = self.conn.execute(
                "SELECT uuid, nfc_uid, timestamp, id_prof, jeton_cle, mode FROM pointages "
                "WHERE synced = 0 ORDER BY timestamp LIMIT ?", (limite,)).fetchall()
        lot = []
        for u, n, t, prof, jeton, mode in lignes:
            p = {"uuid": u, "nfc_uid": n, "timestamp": t}
            if prof:
                p.update(id_prof=prof, jeton_cle=jeton)
            elif mode:
                p.update(mode=mode, jeton_cle=jeton)
            lot.append(p)
        return lot

    def marquer_envoyes(self, uuids: list):
        if not uuids:
            return
        with self.verrou:
            self.conn.executemany("UPDATE pointages SET synced = 1 WHERE uuid = ?", [(u,) for u in uuids])
            self.conn.commit()

    def nb_en_attente(self) -> int:
        with self.verrou:
            return self.conn.execute("SELECT COUNT(*) FROM pointages WHERE synced = 0").fetchone()[0]

    def nettoyer(self, jours: int):
        """Supprime les pointages déjà envoyés depuis plus de `jours` jours (RGPD + place)."""
        limite = (datetime.now(timezone.utc) - timedelta(days=jours)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self.verrou:
            self.conn.execute("DELETE FROM pointages WHERE synced = 1 AND timestamp < ?", (limite,))
            self.conn.commit()
