"""Clé USB du prof : branchée sur n'importe quel boîtier, les bips vont à SES cours."""
import json
from datetime import timedelta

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
