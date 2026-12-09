"""Prépare la base pour la démo de l'oral (lancé par demo_oral/1 - Preparer la demo.bat).

    python -m outils.preparer_demo --prof 1 --boitier RPI-001

1. Remet le boîtier « à zéro » : aucun prof, ni SAE ni accueil, aucune clé retenue.
   En branchant la clé USB du prof pendant la démo, on voit le prof apparaître.
2. Crée un cours EN COURS maintenant (début il y a 5 min, 1 h 30) pour le prof de la clé,
   avec la classe des cartes de démo : les badges de la démo vont dedans.
3. Crée un cours PASSÉ (hier 10h-11h30) sans aucun badge : il affiche « Pas d'appel ».
Les cours de démo portent un identifiant « demo-oral-... » : relancer le script les remplace.
Ils ont commencé avant maintenant, donc la synchro de l'emploi du temps ne les efface pas.
"""
import argparse
import webbrowser
from collections import Counter
from datetime import timedelta

import models
from database import SessionLocal, engine
from services.temps import maintenant_paris

URL = "http://localhost:8000"


def classe_des_cartes_de_demo(db):
    """Classe des étudiants qui ont badgé le plus récemment (les cartes de démo),
    sinon la classe qui a le plus d'étudiants avec une carte."""
    depuis = maintenant_paris() - timedelta(days=30)
    uids = [u for (u,) in db.query(models.PointageDB.nfc_uid)
            .filter(models.PointageDB.timestamp >= depuis)
            .order_by(models.PointageDB.timestamp.desc()).limit(50)]
    compte = Counter()
    for carte in db.query(models.CarteDB).filter(models.CarteDB.nfc_uid.in_(uids)).all():
        for g in carte.etudiant.groupes:
            compte[g.id] += 1
    if not compte:
        for carte in db.query(models.CarteDB).all():
            for g in carte.etudiant.groupes:
                compte[g.id] += 1
    if not compte:
        raise SystemExit("Aucun étudiant n'a de carte : associez d'abord des cartes (Scanner la carte).")
    return db.get(models.GroupeDB, compte.most_common(1)[0][0])


def main():
    parser = argparse.ArgumentParser(description="Prépare la démo de l'oral")
    parser.add_argument("--prof", type=int, required=True, help="id du prof de la clé USB de démo (dossier cles_usb)")
    parser.add_argument("--boitier", default="RPI-001")
    parser.add_argument("--sans-navigateur", action="store_true")
    args = parser.parse_args()

    models.Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    prof = db.get(models.ProfesseurDB, args.prof)
    boitier = db.get(models.BoitierDB, args.boitier)
    if not prof:
        raise SystemExit(f"Prof n°{args.prof} introuvable.")
    if not boitier:
        raise SystemExit(f"Boîtier {args.boitier} introuvable (Configuration > Boîtiers).")

    # 1. Boîtier à zéro
    boitier.id_prof = boitier.id_prof_cle = None
    boitier.mode_sae = boitier.accueil = boitier.cle_sae = False

    # 2 et 3. Cours de démo (les anciens sont remplacés)
    anciens = db.query(models.SeanceDB).filter(models.SeanceDB.uid_ical.like("demo-oral-%")).all()
    ids_anciens = [s.id for s in anciens]
    if ids_anciens:
        db.query(models.PointageDB).filter(models.PointageDB.id_seance.in_(ids_anciens)) \
            .update({"id_seance": None}, synchronize_session=False)
        db.query(models.PresenceManuelleDB).filter(models.PresenceManuelleDB.id_seance.in_(ids_anciens)) \
            .delete(synchronize_session=False)
        for s in anciens:
            db.delete(s)

    cours = db.query(models.EnseignementDB).filter_by(code_cours="DEMO-ORAL").first()
    if not cours:
        cours = models.EnseignementDB(code_cours="DEMO-ORAL", libelle="Démo oral BipClasse")
        db.add(cours)
    salle = boitier.salle or db.query(models.SalleDB).first()
    groupe = classe_des_cartes_de_demo(db)
    db.flush()

    maintenant = maintenant_paris().replace(second=0, microsecond=0)
    en_cours = models.SeanceDB(uid_ical="demo-oral-en-cours", id_enseignement=cours.id, id_groupe=groupe.id,
                               id_salle=salle.id, id_prof=prof.id,
                               date_debut=maintenant - timedelta(minutes=5),
                               date_fin=maintenant + timedelta(minutes=85))
    hier = (maintenant - timedelta(days=1)).replace(hour=10, minute=0)
    passe = models.SeanceDB(uid_ical="demo-oral-passe", id_enseignement=cours.id, id_groupe=groupe.id,
                            id_salle=salle.id, id_prof=prof.id,
                            date_debut=hier, date_fin=hier + timedelta(minutes=90))
    db.add_all([en_cours, passe])
    db.commit()

    print(f"Boîtier {boitier.device_id} remis à zéro (aucun prof, ni SAE ni accueil).")
    print(f"Prof de la démo : {prof.prenom} {prof.nom} (n°{prof.id}) - classe {groupe.nom_groupe}")
    print(f"Cours EN COURS  : {en_cours.date_debut:%H:%M}-{en_cours.date_fin:%H:%M}  {URL}/admin/seances/{en_cours.id}")
    print(f"Cours PASSÉ     : hier 10:00-11:30 (Pas d'appel)  {URL}/admin/seances/{passe.id}")
    if not args.sans_navigateur:
        webbrowser.open(f"{URL}/admin/configuration#boitiers")
        webbrowser.open(f"{URL}/admin/seances/{en_cours.id}")


if __name__ == "__main__":
    main()
