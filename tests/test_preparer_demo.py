"""Script de préparation de la démo de l'oral (outils/preparer_demo.py)."""
import sys

import models
from outils import preparer_demo


def lancer(monkeypatch, prof_id):
    monkeypatch.setattr(sys, "argv", ["preparer_demo", "--prof", str(prof_id), "--sans-navigateur"])
    preparer_demo.main()


def test_prepare_boitier_et_cours(monkeypatch, db, iut):
    prof_id = iut["cours2"].id_prof
    boitier = db.get(models.BoitierDB, "RPI-001")
    boitier.mode_sae = True
    db.commit()
    lancer(monkeypatch, prof_id)
    lancer(monkeypatch, prof_id)            # relancé : les cours de démo sont remplacés, pas doublés
    db.expire_all()
    b = db.get(models.BoitierDB, "RPI-001")
    assert (b.id_prof, b.mode_sae, b.accueil, b.id_prof_cle) == (None, False, False, None)
    demo = db.query(models.SeanceDB).filter(models.SeanceDB.uid_ical.like("demo-oral-%")).all()
    assert sorted(s.uid_ical for s in demo) == ["demo-oral-en-cours", "demo-oral-passe"]
    assert all(s.id_prof == prof_id for s in demo)
