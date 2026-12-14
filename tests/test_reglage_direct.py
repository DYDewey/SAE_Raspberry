"""Un réglage changé dans le site (Configuration, rôle secrétariat) s'applique tout de
suite au boîtier, même avec une clé USB branchée, sans la regénérer ni redémarrer."""
import models
from conftest import utc
from test_aide import connecter_admin
from test_boitier import boitier  # noqa: F401  (fixture)
from test_cle_usb import prof2_avec_cle, secretaire, sync


def modifier(client, **champs):
    client.post("/admin/configuration/boitiers/RPI-001/modifier", data=champs)


def test_prof_change_dans_le_site_avec_cle_branchee(client, db, iut):
    connecter_admin(client)
    prof1 = db.get(models.ProfesseurDB, iut["cours1"].id_prof)
    prof2 = prof2_avec_cle(db, iut)
    cle = {"id_prof": prof2.id, "jeton": "cle-anne"}
    sync(client, cle=cle)                                   # la clé de prof2 règle le boîtier
    modifier(client, id_prof=str(prof1.id))                 # puis l'admin remet prof1
    sync(client, [{"uuid": "d1", "nfc_uid": "AA000001", "timestamp": utc(8, 5),
                   "id_prof": prof2.id, "jeton_cle": "cle-anne"}], cle=cle)
    assert db.get(models.PointageDB, "d1").id_seance == iut["cours1"].id


def test_bip_hors_ligne_d_une_autre_cle_garde_sa_cle(client, db, iut):
    connecter_admin(client)
    prof2 = prof2_avec_cle(db, iut)
    # Bip fait hors ligne avec la clé de prof2, envoyé alors qu'aucune clé n'est branchée
    sync(client, [{"uuid": "d2", "nfc_uid": "BB000009", "timestamp": utc(8, 5),
                   "id_prof": prof2.id, "jeton_cle": "cle-anne"}])
    assert db.get(models.PointageDB, "d2").id_seance == iut["cours2"].id


def test_synchro_renvoie_le_reglage(client, db, iut):
    connecter_admin(client)
    prof1 = db.get(models.ProfesseurDB, iut["cours1"].id_prof)
    assert sync(client).json()["reglages"]["accueil"] is False
    modifier(client, id_prof=str(prof1.id), accueil="1")
    r = sync(client).json()["reglages"]
    assert (r["id_prof"], r["accueil"], r["mode_sae"]) == (prof1.id, True, False)
    # Prof passé au secrétariat : le boîtier devient boîtier d'accueil tout de suite
    modifier(client, id_prof=str(prof1.id))
    client.post(f"/admin/professeurs/{prof1.id}/secretaire")
    assert sync(client).json()["reglages"]["accueil"] is True


def test_secretaire_dans_le_site_n_est_pas_une_presence(client, db, iut):
    connecter_admin(client)
    sec = secretaire(db)
    modifier(client, id_prof=str(sec.id))
    sync(client, [{"uuid": "d3", "nfc_uid": "AA000001", "timestamp": utc(8, 5)}])
    assert db.get(models.PointageDB, "d3").id_seance is None


def test_le_boitier_applique_le_reglage(boitier, client, db, iut):  # noqa: F811
    local, synchro, reseau, _ = boitier
    connecter_admin(client)
    synchro._cycle()
    assert synchro.accueil is False
    modifier(client, accueil="1")
    synchro._cycle()                                        # synchro suivante : quelques secondes
    assert synchro.accueil is True
