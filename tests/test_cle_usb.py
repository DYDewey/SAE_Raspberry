"""Clé USB du prof : branchée sur n'importe quel boîtier, les bips vont à SES cours."""
import json
from datetime import datetime, timedelta, timezone

import models
from conftest import DEBUT, utc
from services.presences import rattacher_pointages
from test_aide import connecter_admin

ENTETE_1 = {"Authorization": "Bearer jeton-1"}


def bip(uuid, uid, **cle):
    return {"uuid": uuid, "nfc_uid": uid, "timestamp": utc(8, 5), **cle}


def envoyer(client, lot):
    return client.post("/api/v1/sync", json={"device_id": "RPI-001", "batch": lot}, headers=ENTETE_1)


def prof2_avec_cle(db, iut):
    prof2 = db.get(models.ProfesseurDB, iut["cours2"].id_prof)
    prof2.jeton_cle = "cle-anne"
    db.commit()
    return prof2


def test_cle_du_prof_rattache_a_son_cours(client, db, iut):
    # RPI-001 est le boîtier attitré de prof1, mais la clé de prof2 y est branchée
    prof2 = prof2_avec_cle(db, iut)
    envoyer(client, [bip("u1", "BB000009", id_prof=prof2.id, jeton_cle="cle-anne")])
    p = db.get(models.PointageDB, "u1")
    assert p.id_prof == prof2.id
    assert p.id_seance == iut["cours2"].id


def test_mauvais_jeton_ignore(client, db, iut):
    prof2 = prof2_avec_cle(db, iut)
    envoyer(client, [bip("u1", "BB000009", id_prof=prof2.id, jeton_cle="vieille-cle")])
    p = db.get(models.PointageDB, "u1")
    assert p.id_prof is None
    assert p.id_seance == iut["cours1"].id      # repli : prof attitré du boîtier


def test_sans_cle_comportement_inchange(client, db, iut):
    envoyer(client, [bip("u1", "AA000001")])
    assert db.get(models.PointageDB, "u1").id_seance == iut["cours1"].id


def test_recalcul_garde_le_prof_de_la_cle(client, db, iut):
    """Changer le prof du boîtier ne doit pas déplacer les bips faits avec une clé."""
    prof2 = prof2_avec_cle(db, iut)
    envoyer(client, [bip("u1", "BB000009", id_prof=prof2.id, jeton_cle="cle-anne")])
    rattacher_pointages(db, DEBUT - timedelta(days=1), DEBUT + timedelta(days=1))
    db.expire_all()
    assert db.get(models.PointageDB, "u1").id_seance == iut["cours2"].id


def test_admin_telecharge_prof_json(client, db, iut):
    connecter_admin(client)
    prof2 = db.get(models.ProfesseurDB, iut["cours2"].id_prof)
    r = client.post(f"/admin/professeurs/{prof2.id}/cle-usb")
    assert r.status_code == 200
    assert "prof.json" in r.headers["content-disposition"]
    contenu = json.loads(r.text)
    db.expire_all()
    assert contenu["id_prof"] == prof2.id
    assert contenu["jeton"] == db.get(models.ProfesseurDB, prof2.id).jeton_cle
    # Regénérer invalide l'ancienne clé
    r2 = client.post(f"/admin/professeurs/{prof2.id}/cle-usb")
    assert json.loads(r2.text)["jeton"] != contenu["jeton"]


# ---------- Côté boîtier (Raspberry Pi) ----------
import sqlite3

from conftest import cle_usb, stockage
from test_boitier import boitier  # noqa: F401  (fixture)


class SignauxNotes:
    def __init__(self):
        self.vus = []

    def __getattr__(self, nom):
        return lambda *a: self.vus.append(nom)


def brancher(dossier, prof):
    dossier.mkdir(exist_ok=True)
    (dossier / "prof.json").write_text(json.dumps(prof), encoding="utf-8")


def test_boitier_hors_ligne_puis_synchro_avec_cle(boitier, db, iut, tmp_path, monkeypatch):  # noqa: F811
    local, sync, reseau, _ = boitier
    prof2 = prof2_avec_cle(db, iut)
    cle = tmp_path / "cle"
    monkeypatch.setattr(cle_usb.config, "CLE_USB_SIMULEE", str(cle))
    signaux = SignauxNotes()
    surveillance = cle_usb.SurveillanceCle(signaux)

    brancher(cle, {"id_prof": prof2.id, "nom": "Anne Durand", "jeton": "cle-anne"})
    surveillance.verifier()
    assert signaux.vus == ["cle_lue"]
    reseau.coupe = True
    local.ajouter("BB000009", surveillance.champs_pointage())     # bip clé branchée
    (cle / "prof.json").unlink()                                   # clé retirée
    surveillance.verifier()
    assert signaux.vus[-1] == "cle_retiree"
    local.ajouter("BB000009", surveillance.champs_pointage())     # bip après retrait
    sync._cycle()
    assert local.nb_en_attente() == 2                              # gardés hors ligne

    # Les bips sont datés de maintenant : on les place pendant le cours de test (8h05)
    local.conn.execute("UPDATE pointages SET timestamp = ?", (utc(8, 5),))
    local.conn.commit()
    reseau.coupe = False
    sync._cycle()
    # Les deux bips (clé branchée puis retirée) vont au cours du prof de la clé
    assert [p.id_seance for p in db.query(models.PointageDB).all()] == [iut["cours2"].id] * 2


def test_prof_garde_apres_retrait_et_redemarrage(tmp_path, monkeypatch):
    cle = tmp_path / "cle"
    monkeypatch.setattr(cle_usb.config, "CLE_USB_SIMULEE", str(cle))
    local = stockage.Stockage(str(tmp_path / "b.db"))
    surveillance = cle_usb.SurveillanceCle(SignauxNotes(), local)
    brancher(cle, {"id_prof": 7, "nom": "Anne Durand", "jeton": "j7"})
    surveillance.verifier()
    (cle / "prof.json").unlink()
    surveillance.verifier()
    assert surveillance.champs_pointage() == {"id_prof": 7, "jeton_cle": "j7"}
    # Redémarrage du boîtier : le prof est relu dans la base locale
    relance = cle_usb.SurveillanceCle(SignauxNotes(), stockage.Stockage(str(tmp_path / "b.db")))
    assert relance.champs_pointage() == {"id_prof": 7, "jeton_cle": "j7"}
    # Une autre clé remplace le prof
    brancher(cle, {"id_prof": 8, "nom": "Paul Martin", "jeton": "j8"})
    relance.verifier()
    assert relance.champs_pointage()["id_prof"] == 8


def test_prof_json_invalide_refuse(tmp_path, monkeypatch):
    cle = tmp_path / "cle"
    monkeypatch.setattr(cle_usb.config, "CLE_USB_SIMULEE", str(cle))
    signaux = SignauxNotes()
    surveillance = cle_usb.SurveillanceCle(signaux)
    brancher(cle, {"nom": "sans id ni jeton"})
    for _ in range(cle_usb.ESSAIS_CLE - 1):          # on réessaie d'abord en silence
        surveillance.verifier()
    assert signaux.vus == []
    surveillance.verifier()
    assert signaux.vus == ["erreur"]
    assert surveillance.champs_pointage() == {}


def test_ancienne_base_locale_migree(tmp_path):
    """Un boîtier déjà en service garde ses bips en attente après la mise à jour."""
    chemin = tmp_path / "ancien.db"
    conn = sqlite3.connect(chemin)
    conn.execute("CREATE TABLE pointages (uuid TEXT PRIMARY KEY, nfc_uid TEXT NOT NULL, "
                 "timestamp TEXT NOT NULL, synced INTEGER NOT NULL DEFAULT 0)")
    conn.execute("INSERT INTO pointages VALUES ('u1', 'AA000001', '2026-10-12T06:00:00Z', 0)")
    conn.commit()
    conn.close()
    local = stockage.Stockage(str(chemin))
    assert local.a_envoyer(10) == [{"uuid": "u1", "nfc_uid": "AA000001", "timestamp": "2026-10-12T06:00:00Z"}]


# ---------- Clé du secrétariat : n'importe quel boîtier enregistre les cartes ----------

def sync(client, lot=(), cle=None):
    return client.post("/api/v1/sync", json={"device_id": "RPI-001", "batch": list(lot), "cle": cle},
                       headers=ENTETE_1)


def secretaire(db):
    s = models.ProfesseurDB(nom="Secret", prenom="Flo", secretaire=True, jeton_cle="cle-flo")
    db.add(s)
    db.commit()
    return s


def test_cle_secretaire_permet_d_enregistrer_une_carte(client, db, iut):
    connecter_admin(client)
    sec = secretaire(db)
    etudiant = iut["etudiants"][0]
    # Sans la clé, RPI-001 (boîtier de salle) est refusé pour « Scanner la carte »
    r = client.post("/admin/scan/demarrer", data={"device_id": "RPI-001", "etudiant_id": etudiant.id})
    assert r.status_code == 400
    # La clé de la secrétaire est annoncée par le boîtier : il devient boîtier d'accueil
    sync(client, cle={"id_prof": sec.id, "jeton": "cle-flo"})
    r = client.post("/admin/scan/demarrer", data={"device_id": "RPI-001", "etudiant_id": etudiant.id})
    assert r.json()["statut"] == "attente"
    maintenant = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    r = sync(client, [{"uuid": "e1", "nfc_uid": "CC000001", "timestamp": maintenant,
                       "id_prof": sec.id, "jeton_cle": "cle-flo"}], cle={"id_prof": sec.id, "jeton": "cle-flo"})
    assert r.json()["enrolement"] is True
    assert client.get("/admin/scan/etat").json()["statut"] == "trouve"
    db.expire_all()
    assert db.get(models.EtudiantDB, etudiant.id).carte.nfc_uid == "CC000001"


def test_bip_secretaire_n_est_pas_une_presence(client, db, iut):
    sec = secretaire(db)
    sync(client, [{"uuid": "s1", "nfc_uid": "AA000001", "timestamp": utc(8, 5),
                   "id_prof": sec.id, "jeton_cle": "cle-flo"}])
    assert db.get(models.PointageDB, "s1").id_seance is None


def test_fausse_cle_secretaire_refusee(client, db, iut):
    connecter_admin(client)
    sec = secretaire(db)
    sync(client, cle={"id_prof": sec.id, "jeton": "faux"})
    r = client.post("/admin/scan/demarrer", data={"device_id": "RPI-001", "etudiant_id": 0})
    assert r.status_code == 400


def test_basculer_secretaire_et_prof_json(client, db, iut):
    connecter_admin(client)
    prof1 = db.get(models.ProfesseurDB, iut["cours1"].id_prof)
    client.post(f"/admin/professeurs/{prof1.id}/secretaire")
    assert json.loads(client.post(f"/admin/professeurs/{prof1.id}/cle-usb").text)["secretaire"] is True


# ---------- Clé SAE : n'importe quel boîtier passe en mode SAE ----------

def test_cle_sae_rattache_a_la_sae_du_groupe(client, db, iut):
    connecter_admin(client)
    # SAE du TD1 à 8h, dans une autre salle avec un autre prof que RPI-001
    sae = models.EnseignementDB(code_cours="SAE1.01", libelle="SAE 1.01 Projet")
    db.add(sae)
    db.flush()
    c2 = iut["cours2"]
    seance_sae = models.SeanceDB(id_enseignement=sae.id, id_groupe=iut["cours1"].id_groupe, id_salle=c2.id_salle,
                                 id_prof=c2.id_prof, date_debut=c2.date_debut, date_fin=c2.date_fin)
    db.add(seance_sae)
    db.commit()
    jeton = json.loads(client.post("/admin/configuration/cle-sae").text)["jeton"]
    sync(client, [{"uuid": "a1", "nfc_uid": "AA000001", "timestamp": utc(8, 5), "mode": "sae", "jeton_cle": jeton},
                  {"uuid": "a2", "nfc_uid": "AA000002", "timestamp": utc(8, 5), "mode": "sae", "jeton_cle": "faux"}])
    assert db.get(models.PointageDB, "a1").id_seance == seance_sae.id
    assert db.get(models.PointageDB, "a2").id_seance == iut["cours1"].id    # fausse clé : comme avant


def test_boitier_cle_sae_et_secretaire(tmp_path, monkeypatch):
    """Côté Pi : la clé SAE part avec les bips ; la clé secrétaire est reconnue."""
    cle = tmp_path / "cle"
    monkeypatch.setattr(cle_usb.config, "CLE_USB_SIMULEE", str(cle))
    local = stockage.Stockage(str(tmp_path / "b.db"))
    surveillance = cle_usb.SurveillanceCle(SignauxNotes(), local)
    brancher(cle, {"mode": "sae", "nom": "SAE", "jeton": "js"})
    surveillance.verifier()
    assert surveillance.cle_active() == {"mode": "sae", "jeton": "js"}
    local.ajouter("AA000001", surveillance.champs_pointage())
    assert local.a_envoyer(10)[0]["mode"] == "sae"
    assert not surveillance.secretaire
    (cle / "prof.json").unlink()
    surveillance.verifier()
    brancher(cle, {"id_prof": 33, "nom": "Flo", "jeton": "jf", "secretaire": True})
    surveillance.verifier()
    assert surveillance.secretaire


def test_la_cle_regle_le_boitier(client, db, iut):
    """Clé d'un prof : ce prof, ni SAE ni accueil. Secrétariat : accueil. SAE : mode SAE."""
    connecter_admin(client)
    prof2 = prof2_avec_cle(db, iut)
    sec = secretaire(db)
    jeton_sae = json.loads(client.post("/admin/configuration/cle-sae").text)["jeton"]

    def etat():
        db.expire_all()
        b = db.get(models.BoitierDB, "RPI-001")
        return b.id_prof, b.accueil, b.mode_sae

    sync(client, cle={"mode": "sae", "jeton": jeton_sae})
    assert etat() == (None, False, True)
    sync(client, cle={"id_prof": sec.id, "jeton": "cle-flo"})
    assert etat() == (sec.id, True, False)
    sync(client, cle={"id_prof": prof2.id, "jeton": "cle-anne"})
    assert etat() == (prof2.id, False, False)
    assert "réglé par clé USB" in client.get("/admin/configuration").text


def test_reglage_manuel_pas_ecrase_par_la_meme_cle(client, db, iut):
    connecter_admin(client)
    prof2 = prof2_avec_cle(db, iut)
    sync(client, cle={"id_prof": prof2.id, "jeton": "cle-anne"})
    client.post("/admin/configuration/boitiers/RPI-001/modifier", data={"id_prof": "", "mode_sae": "1"})
    sync(client, cle={"id_prof": prof2.id, "jeton": "cle-anne"})          # même clé : rien ne change
    db.expire_all()
    b = db.get(models.BoitierDB, "RPI-001")
    assert (b.id_prof, b.mode_sae) == (None, True)


def test_fausse_cle_ne_change_rien(client, db, iut):
    prof1_id = iut["cours1"].id_prof
    prof2 = prof2_avec_cle(db, iut)
    sync(client, cle={"id_prof": prof2.id, "jeton": "faux"})
    db.expire_all()
    assert db.get(models.BoitierDB, "RPI-001").id_prof == prof1_id


def test_cle_lue_au_deuxieme_essai(tmp_path, monkeypatch):
    """Le bureau du Pi ouvre la clé en même temps : 1re lecture ratée, 2e réussie, pas de LED rouge."""
    monkeypatch.setattr(cle_usb.config, "CLE_USB_SIMULEE", "")
    partition = tmp_path / "usb-CLE-0:0-part1"
    monkeypatch.setattr(cle_usb, "cles_branchees", lambda: {partition})
    lectures = iter([None, {"id_prof": 1, "nom": "Marguerite", "jeton": "j1"}])
    monkeypatch.setattr(cle_usb, "lire_cle", lambda p: next(lectures))
    signaux = SignauxNotes()
    surveillance = cle_usb.SurveillanceCle(signaux)
    surveillance.verifier()
    surveillance.verifier()
    assert signaux.vus == ["cle_lue"]
    assert surveillance.champs_pointage()["id_prof"] == 1
