"""Étudiants : liste, import Excel, cartes NFC, fiche individuelle et suivi des absences."""
import io
import re
import zipfile
from datetime import timedelta

import pandas as pd
from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import config
import models
from database import get_db
from services import scan, scodoc
from services.etudiants import associer_carte, importer_etudiants
from services.fin_annee import PROMOS
from services.export import XLSX, excel_absences, excel_avec_entete
from services.groupes import cle as cle_groupe
from services.presences import (absences_detaillees, bilan_etudiants, bilan_par_classe, etudiants_par_groupe,
                                historique_etudiant, pourcentage, SEUIL_RISQUE, taux, taux_risque)
from services.temps import debut_annee_universitaire, lire_date, maintenant_paris
from web import admin_requis, flash, groupes_par_promo, render

router = APIRouter(prefix="/admin", dependencies=[Depends(admin_requis)], tags=["Étudiants"])


def _groupes(db):
    return db.query(models.GroupeDB).order_by(models.GroupeDB.nom_groupe).all()


def _filtre_groupe(db, requete, groupe: int):
    """Mêmes étudiants que l'émargement d'un cours de ce groupe : BUT3-TD3-PB = la moitié
    PB du TD3, BUT3-TD3 = tout le TD3, BUT3 = toute la promo (voir services/groupes.py)."""
    ids = [e.id for e in etudiants_par_groupe(db, [groupe]).get(groupe, [])]
    return requete.filter(models.EtudiantDB.id.in_(ids))


def _classe(e) -> str:
    """Classe d'un étudiant = son TD (BUT1-TD1 ; apprentis BUT3-TD2-APP -> BUT3-TD2),
    sinon sa promo (BUT3), sinon « Sans groupe »."""
    noms = sorted(cle_groupe(g.nom_groupe) for g in e.groupes)
    td = [n for n in noms if re.fullmatch(r"BUT\d-TD\d+", n)]
    return td[0] if td else (noms[0].split("-")[0] if noms else "Sans groupe")


def _periode(du: str, au: str):
    """Période de suivi : par défaut depuis le 1er septembre jusqu'à aujourd'hui."""
    debut = lire_date(du, debut_annee_universitaire())
    fin = lire_date(au, maintenant_paris()).replace(hour=23, minute=59, second=59)
    return debut, fin


# ==========================================
# Liste et import
# ==========================================

@router.get("/etudiants")
def liste_etudiants(request: Request, groupe: int = None, q: str = "", sans_carte: bool = False,
                    db: Session = Depends(get_db)):
    requete = db.query(models.EtudiantDB)
    if groupe:
        requete = _filtre_groupe(db, requete, groupe)
    if q.strip():
        motif = f"%{q.strip()}%"
        requete = requete.filter(or_(models.EtudiantDB.nom.ilike(motif), models.EtudiantDB.prenom.ilike(motif),
                                     models.EtudiantDB.numero_etudiant.ilike(motif)))
    if sans_carte:
        requete = requete.filter(~models.EtudiantDB.carte.has())
    etudiants = requete.order_by(models.EtudiantDB.nom, models.EtudiantDB.prenom).all()
    # Rangés par classe (promo, puis TD, puis TP), puis par nom ; sans groupe à la fin
    etudiants.sort(key=lambda e: (not e.groupes, ",".join(sorted(g.nom_groupe for g in e.groupes))))
    # Un bloc repliable par classe (BUT1-TD1…) sur la page
    classes = {}
    for e in etudiants:
        classes.setdefault(_classe(e), []).append(e)
    # Taux de présence de chacun depuis la rentrée (cours avec appel uniquement)
    debut, fin = _periode(None, None)
    bilans = {b["etudiant"].id: b for b in bilan_etudiants(db, etudiants, debut, fin)}

    return render(request, "etudiants/liste.html", actif="etudiants",
                  etudiants=etudiants, classes=classes, bilans=bilans, groupes=groupes_par_promo(_groupes(db)),
                  groupe_choisi=groupe, q=q, sans_carte=sans_carte,
                  total=db.query(models.EtudiantDB).count(),
                  total_sans_carte=db.query(models.EtudiantDB).filter(~models.EtudiantDB.carte.has()).count(),
                  **_contexte_scan(request, db))


@router.post("/etudiants/import")
def import_excel(request: Request, fichier: UploadFile = File(...), db: Session = Depends(get_db)):
    try:
        r = importer_etudiants(db, fichier.file.read())
        flash(request, f"Import terminé : {r['ajoutes']} étudiant(s) ajouté(s), {r['mis_a_jour']} mis à jour.")
    except ValueError as e:
        db.rollback()
        flash(request, str(e), "danger")
    except Exception as e:
        db.rollback()
        flash(request, f"Fichier illisible : {e}", "danger")
    return RedirectResponse(url="/admin/etudiants", status_code=303)


@router.post("/etudiants/{etudiant_id}/carte")
def modifier_carte(etudiant_id: int, request: Request, nfc_uid: str = Form(""), retour: str = Form(""),
                   db: Session = Depends(get_db)):
    etudiant = db.get(models.EtudiantDB, etudiant_id)
    if etudiant:
        flash(request, associer_carte(db, etudiant, nfc_uid))
    return RedirectResponse(url=retour if retour.startswith("/admin") else "/admin/etudiants", status_code=303)


# ==========================================
# Scan d'une carte sur un boîtier (bouton "Scanner")
# ==========================================

def _contexte_scan(request: Request, db: Session) -> dict:
    """Boîtiers proposés pour le scan : seulement ceux cochés "Accueil" dans Configuration.
    Par défaut : le dernier utilisé, sinon le premier en ligne."""
    seuil = maintenant_paris() - timedelta(minutes=config.BOITIER_EN_LIGNE_MIN)
    boitiers = [b for b in db.query(models.BoitierDB).order_by(models.BoitierDB.device_id).all()
                if scan.est_accueil(b)]
    ids = [b.device_id for b in boitiers]
    en_ligne = {b.device_id for b in boitiers if b.derniere_synchro and b.derniere_synchro >= seuil}
    choisi = request.session.get("scan_boitier")
    if choisi not in ids:
        # Priorité : boîtier en ligne sans professeur (accueil), puis n'importe quel boîtier en ligne
        choisi = next((b.device_id for b in boitiers if b.device_id in en_ligne and not b.id_prof),
                      next((i for i in ids if i in en_ligne), ids[0] if ids else None))
    return {
        "boitiers_scan": [{"id": b.device_id,
                           "en_ligne": b.device_id in en_ligne,
                           "prof": (f"clé de {b.prof_cle.prenom} {b.prof_cle.nom}" if b.prof_cle
                                    else f"{b.professeur.nom} {b.professeur.prenom}" if b.professeur else "")}
                          for b in boitiers],
        "boitier_scan": choisi,
    }


@router.post("/scan/demarrer")
def scan_demarrer(request: Request, device_id: str = Form(...), etudiant_id: int = Form(0),
                  db: Session = Depends(get_db)):
    boitier = db.get(models.BoitierDB, device_id)
    if not boitier:
        return JSONResponse({"statut": "erreur", "message": "Boîtier inconnu"}, status_code=400)
    if not scan.est_accueil(boitier):
        return JSONResponse({"statut": "erreur", "message": f"{device_id} n'est pas un boîtier d'accueil : cochez "
                             "« Accueil » dans Configuration pour y enregistrer des cartes."}, status_code=400)
    request.session["scan_boitier"] = device_id
    scan.demarrer(device_id, etudiant_id or None)
    return JSONResponse({"statut": "attente", "restant": scan.DUREE_ATTENTE_S})


@router.get("/scan/etat")
def scan_etat(db: Session = Depends(get_db)):
    return JSONResponse(scan.verifier(db))


@router.post("/scan/annuler")
def scan_annuler():
    scan.annuler()
    return JSONResponse({"statut": "aucun"})


# ==========================================
# Ajout / modification / suppression
# ==========================================

@router.get("/etudiants/nouveau")
def page_nouvel_etudiant(request: Request, db: Session = Depends(get_db)):
    return render(request, "etudiants/formulaire.html", actif="etudiants", etudiant=None,
                  groupes=groupes_par_promo(_groupes(db)), **_contexte_scan(request, db))


@router.post("/etudiants/nouveau")
def creer_etudiant(request: Request, numero_etudiant: str = Form(...), nom: str = Form(...),
                   prenom: str = Form(...), groupes_ids: list[int] = Form([]), nfc_uid: str = Form(""),
                   db: Session = Depends(get_db)):
    if db.query(models.EtudiantDB).filter(models.EtudiantDB.numero_etudiant == numero_etudiant.strip()).first():
        flash(request, f"Le numéro {numero_etudiant} existe déjà.", "danger")
        return RedirectResponse(url="/admin/etudiants/nouveau", status_code=303)
    etudiant = models.EtudiantDB(
        numero_etudiant=numero_etudiant.strip(), nom=nom.strip(), prenom=prenom.strip(),
        groupes=db.query(models.GroupeDB).filter(models.GroupeDB.id.in_(groupes_ids)).all(),
    )
    db.add(etudiant)
    db.commit()
    associer_carte(db, etudiant, nfc_uid)
    flash(request, f"{etudiant.prenom} {etudiant.nom} a été ajouté(e).")
    return RedirectResponse(url="/admin/etudiants", status_code=303)


@router.get("/etudiants/{etudiant_id}/modifier")
def page_modifier_etudiant(etudiant_id: int, request: Request, db: Session = Depends(get_db)):
    etudiant = db.get(models.EtudiantDB, etudiant_id)
    if not etudiant:
        return RedirectResponse(url="/admin/etudiants", status_code=303)
    return render(request, "etudiants/formulaire.html", actif="etudiants", etudiant=etudiant,
                  groupes=groupes_par_promo(_groupes(db)), **_contexte_scan(request, db))


@router.post("/etudiants/{etudiant_id}/modifier")
def modifier_etudiant(etudiant_id: int, request: Request, numero_etudiant: str = Form(...),
                      nom: str = Form(...), prenom: str = Form(...), groupes_ids: list[int] = Form([]),
                      nfc_uid: str = Form(""), db: Session = Depends(get_db)):
    etudiant = db.get(models.EtudiantDB, etudiant_id)
    if not etudiant:
        return RedirectResponse(url="/admin/etudiants", status_code=303)
    etudiant.numero_etudiant = numero_etudiant.strip()
    etudiant.nom = nom.strip()
    etudiant.prenom = prenom.strip()
    etudiant.groupes = db.query(models.GroupeDB).filter(models.GroupeDB.id.in_(groupes_ids)).all()
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        flash(request, f"Le numéro {numero_etudiant} est déjà utilisé par un autre étudiant.", "danger")
        return RedirectResponse(url=f"/admin/etudiants/{etudiant_id}/modifier", status_code=303)
    message = associer_carte(db, etudiant, nfc_uid)
    flash(request, f"Fiche de {etudiant.prenom} {etudiant.nom} enregistrée. {message}".strip())
    return RedirectResponse(url=f"/admin/etudiants/{etudiant_id}", status_code=303)


@router.post("/etudiants/{etudiant_id}/supprimer")
def supprimer_etudiant(etudiant_id: int, request: Request, db: Session = Depends(get_db)):
    etudiant = db.get(models.EtudiantDB, etudiant_id)
    if etudiant:
        flash(request, f"{etudiant.prenom} {etudiant.nom} a été supprimé(e).", "info")
        db.delete(etudiant)   # la carte est supprimée avec (cascade)
        db.commit()
    return RedirectResponse(url="/admin/etudiants", status_code=303)


# ==========================================
# Fiche étudiant (historique)
# ==========================================

@router.get("/etudiants/{etudiant_id}")
def fiche_etudiant(etudiant_id: int, request: Request, du: str = None, au: str = None,
                   db: Session = Depends(get_db)):
    etudiant = db.get(models.EtudiantDB, etudiant_id)
    if not etudiant:
        flash(request, "Étudiant introuvable.", "warning")
        return RedirectResponse(url="/admin/etudiants", status_code=303)
    debut, fin = _periode(du, au)
    historique = historique_etudiant(db, etudiant, debut, fin)
    compte = {s: sum(1 for h in historique if h["statut"] == s) for s in ("Présent", "En retard", "Absent")}
    justifiees = sum(h["justifiee"] for h in historique)
    justificatifs = (db.query(models.JustificatifDB).filter_by(id_etudiant=etudiant.id)
                     .order_by(models.JustificatifDB.debut.desc()).all())
    return render(request, "etudiants/fiche.html", actif="etudiants", etudiant=etudiant,
                  historique=historique, compte=compte, justifiees=justifiees, justificatifs=justificatifs,
                  taux=taux(compte["Présent"], compte["En retard"], len(historique)),
                  taux_risque=taux_risque(compte["Présent"], compte["En retard"], justifiees, len(historique)),
                  seuil_risque=SEUIL_RISQUE,
                  taux_absence=pourcentage(compte["Absent"], len(historique)),
                  du=debut.strftime("%Y-%m-%d"), au=fin.strftime("%Y-%m-%d"))


@router.post("/etudiants/{etudiant_id}/justificatifs")
def ajouter_justificatif(etudiant_id: int, request: Request, debut: str = Form(...), fin: str = Form(""),
                         motif: str = Form(""), db: Session = Depends(get_db)):
    """Justifie toutes les absences de l'étudiant entre deux dates (incluses)."""
    retour = RedirectResponse(url=f"/admin/etudiants/{etudiant_id}", status_code=303)
    jour_debut = lire_date(debut)
    jour_fin = lire_date(fin, jour_debut)          # fin vide = un seul jour
    if not db.get(models.EtudiantDB, etudiant_id) or not jour_debut:
        flash(request, "Date de début manquante ou invalide.", "danger")
        return retour
    if jour_fin < jour_debut:
        flash(request, "La date de fin est avant la date de début.", "danger")
        return retour
    db.add(models.JustificatifDB(id_etudiant=etudiant_id, debut=jour_debut.date(), fin=jour_fin.date(),
                                 motif=motif.strip()[:255], cree_le=maintenant_paris()))
    db.commit()
    flash(request, f"Justificatif ajouté du {jour_debut:%d/%m/%Y} au {jour_fin:%d/%m/%Y}.")
    return retour


@router.post("/etudiants/{etudiant_id}/justificatifs/{justificatif_id}/supprimer")
def supprimer_justificatif(etudiant_id: int, justificatif_id: int, request: Request,
                           db: Session = Depends(get_db)):
    j = db.get(models.JustificatifDB, justificatif_id)
    if j and j.id_etudiant == etudiant_id:
        db.delete(j)
        db.commit()
        flash(request, "Justificatif supprimé.")
    return RedirectResponse(url=f"/admin/etudiants/{etudiant_id}", status_code=303)


@router.get("/etudiants/{etudiant_id}/export")
def export_fiche(etudiant_id: int, du: str = None, au: str = None, db: Session = Depends(get_db)):
    etudiant = db.get(models.EtudiantDB, etudiant_id)
    if not etudiant:
        return RedirectResponse(url="/admin/etudiants", status_code=303)
    debut, fin = _periode(du, au)
    historique = historique_etudiant(db, etudiant, debut, fin)
    df = pd.DataFrame([{
        "Date": h["bloc"].debut.strftime("%d/%m/%Y"),
        "Horaire": f"{h['bloc'].debut:%H:%M}-{h['bloc'].fin:%H:%M}",
        "Cours": h["bloc"].libelle,
        "Groupe": h["bloc"].nom_groupe,
        "Salle": h["bloc"].nom_salle,
        "Arrivée": h["arrivee"].strftime("%H:%M") if h["arrivee"] else "",
        "Statut": h["statut"],
        "Justifiée": "Oui" if h["justifiee"] else "",
    } for h in historique], columns=["Date", "Horaire", "Cours", "Groupe", "Salle", "Arrivée", "Statut", "Justifiée"])
    justifiees = sum(h["justifiee"] for h in historique)
    nb = {s: sum(1 for h in historique if h["statut"] == s) for s in ("Présent", "En retard", "Absent")}
    entete = [
        f"SUIVI D'ASSIDUITÉ - {etudiant.nom.upper()} {etudiant.prenom}",
        f"N° étudiant : {etudiant.numero_etudiant} | Groupes : {', '.join(g.nom_groupe for g in etudiant.groupes)}",
        f"Période : du {debut:%d/%m/%Y} au {fin:%d/%m/%Y}",
        f"Présences : {nb['Présent']} | Retards : {nb['En retard']} | Absences : {nb['Absent']} (dont {justifiees} justifiée(s))",
    ]
    nom = f"assiduite_{etudiant.numero_etudiant}_{etudiant.nom}.xlsx"
    return StreamingResponse(excel_avec_entete(df, "Assiduité", entete), media_type=XLSX,
                             headers={"Content-Disposition": f"attachment; filename={nom}"})


# ==========================================
# Suivi des absences par classe
# ==========================================

def _bilan(db, groupe, du, au):
    debut, fin = _periode(du, au)
    requete = db.query(models.EtudiantDB)
    if groupe:
        requete = _filtre_groupe(db, requete, groupe)
    bilan = bilan_etudiants(db, requete.all(), debut, fin)
    bilan.sort(key=lambda b: (-b["absent"], -b["retard"], b["etudiant"].nom))
    return bilan, debut, fin


@router.get("/absences")
def suivi_absences(request: Request, groupe: int = None, du: str = None, au: str = None,
                   db: Session = Depends(get_db)):
    if groupe is None:
        groupe = request.session.get("edt_groupe")
    bilan, debut, fin = _bilan(db, groupe, du, au)
    total = {k: sum(b[k] for b in bilan) for k in ("cours", "present", "retard", "absent", "absent_justifie")}
    total["taux_absence"] = pourcentage(total["absent"], total["cours"])
    total["taux_retard"] = pourcentage(total["retard"], total["cours"])
    total["a_risque"] = sum(b["a_risque"] for b in bilan)
    tous_groupes = _groupes(db)
    # Clic sur une carte de classe -> filtre ; 'BUT3-TD2' retrouve aussi le groupe 'BUT3-TD2-APP'
    ids_groupes = {cle_groupe(g.nom_groupe): g.id for g in reversed(tous_groupes)}
    ids_groupes.update({g.nom_groupe: g.id for g in tous_groupes})
    return render(request, "absences.html", actif="absences", bilan=bilan, total=total,
                  classes=bilan_par_classe(bilan), ids_groupes=ids_groupes,
                  scodoc=scodoc.etat_liaison(db), semaine=f"{scodoc.lundi_de():%G-W%V}",
                  taux_global=taux(total["present"], total["retard"], total["cours"]),
                  groupes=groupes_par_promo(tous_groupes), groupe_choisi=groupe,
                  du=debut.strftime("%Y-%m-%d"), au=fin.strftime("%Y-%m-%d"))


@router.get("/absences/detail")
def export_absences_detail(groupe: int = None, du: str = None, au: str = None, db: Session = Depends(get_db)):
    """Une ligne par absence ou retard (date, heures, cours, étudiant) : pour la saisie dans ScoDoc."""
    debut, fin = _periode(du, au)
    requete = db.query(models.EtudiantDB)
    if groupe:
        requete = _filtre_groupe(db, requete, groupe)
    lignes = absences_detaillees(db, requete.all(), debut, fin)
    classe = db.get(models.GroupeDB, groupe) if groupe else None
    nom_groupe = classe.nom_groupe if classe else "tous"
    nb_absents = sum(l["statut"] == "Absent" for l in lignes)
    entete = [
        "ABSENCES ET RETARDS - IUT",
        f"Classe : {nom_groupe}",
        f"Période : du {debut:%d/%m/%Y} au {fin:%d/%m/%Y}",
        f"{nb_absents} absence(s) dont {sum(l['justifiee'] for l in lignes)} justifiée(s), {len(lignes) - nb_absents} retard(s)",
    ]
    return StreamingResponse(excel_absences(lignes, entete), media_type=XLSX, headers={
        "Content-Disposition": f"attachment; filename=absences_detail_{nom_groupe}_{debut:%Y%m%d}_{fin:%Y%m%d}.xlsx"})


@router.get("/absences/scodoc")
def feuille_scodoc(request: Request, groupe: int = 0, semaine: str = None, db: Session = Depends(get_db)):
    """Feuilles d'absences ScoDoc de la semaine (ABS / RET par demi-journée), prêtes à importer :
    groupe = 0 : une feuille par promo liée (un .zip s'il y en a plusieurs) ; sinon la feuille de ce groupe."""
    lundi = scodoc.lundi_de(semaine)
    try:
        if groupe:
            classe = db.get(models.GroupeDB, groupe)
            promo = next((p for p in PROMOS if classe and classe.nom_groupe.startswith(p)), None)
            if not promo:
                raise ValueError("Ce groupe n'appartient à aucune promo BUT1, BUT2 ou BUT3.")
            ids = {e.id for e in etudiants_par_groupe(db, [groupe]).get(groupe, [])}
            sortie, nom, _ = scodoc.generer_feuille(db, promo, lundi, ids)
            nom = nom.replace(".xlsx", f"_{classe.nom_groupe}.xlsx")
            return StreamingResponse(sortie, media_type=XLSX, headers={"Content-Disposition": f"attachment; filename={nom}"})

        promos = [p["promo"] for p in scodoc.etat_liaison(db) if p["total"]]
        if not promos:
            raise ValueError("Aucun étudiant en BUT1, BUT2 ou BUT3.")
        feuilles = []
        for promo in promos:
            sortie, nom, _ = scodoc.generer_feuille(db, promo, lundi)
            feuilles.append((nom.replace(".xlsx", f"_{promo}.xlsx"), sortie.getvalue()))
    except ValueError as e:
        flash(request, str(e), "danger")
        return RedirectResponse(url="/admin/absences", status_code=303)
    if len(feuilles) == 1:
        nom, contenu = feuilles[0]
        return StreamingResponse(io.BytesIO(contenu), media_type=XLSX, headers={"Content-Disposition": f"attachment; filename={nom}"})
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for nom, contenu in feuilles:
            z.writestr(nom, contenu)
    archive.seek(0)
    return StreamingResponse(archive, media_type="application/zip", headers={
        "Content-Disposition": f"attachment; filename=feuilles_scodoc_{lundi:%G-W%V}.zip"})


@router.post("/absences/scodoc/lier")
def lier_scodoc(request: Request, fichier: UploadFile = File(...), db: Session = Depends(get_db)):
    """Relève les identifiants ScoDoc (semestre et étudiants) dans une feuille ScoDoc : une fois par semestre."""
    try:
        r = scodoc.lier_feuille(db, fichier.file.read())
        message = f"{r['promo']} liée à ScoDoc ({r['titre']}) : {r['lies']} étudiant(s) reconnu(s)."
        if r["introuvables"]:
            message += (f" {len(r['introuvables'])} étudiant(s) de ScoDoc absent(s) du site : "
                        + ", ".join(r["introuvables"][:15]) + ("…" if len(r["introuvables"]) > 15 else ""))
        flash(request, message, "warning" if r["introuvables"] else "success")
    except ValueError as e:
        db.rollback()
        flash(request, str(e), "danger")
    except Exception as e:
        db.rollback()
        flash(request, f"Fichier illisible : {e}", "danger")
    return RedirectResponse(url="/admin/absences", status_code=303)


@router.get("/absences/export")
def export_absences(groupe: int = None, du: str = None, au: str = None, db: Session = Depends(get_db)):
    bilan, debut, fin = _bilan(db, groupe, du, au)
    df = pd.DataFrame([{
        "N° Étudiant": b["etudiant"].numero_etudiant,
        "Nom": b["etudiant"].nom,
        "Prénom": b["etudiant"].prenom,
        "Cours": b["cours"],
        "Présences": b["present"],
        "Retards": b["retard"],
        "Absences": b["absent"],
        "Absences justifiées": b["absent_justifie"],
        "Taux de présence (%)": b["taux"] if b["taux"] is not None else "",
    } for b in bilan], columns=["N° Étudiant", "Nom", "Prénom", "Cours", "Présences", "Retards",
                                "Absences", "Absences justifiées", "Taux de présence (%)"])
    nom_groupe = db.get(models.GroupeDB, groupe).nom_groupe if groupe and db.get(models.GroupeDB, groupe) else "tous"
    entete = [
        "BILAN DES ABSENCES - IUT",
        f"Classe : {nom_groupe}",
        f"Période : du {debut:%d/%m/%Y} au {fin:%d/%m/%Y}",
    ]
    return StreamingResponse(excel_avec_entete(df, "Absences", entete), media_type=XLSX,
                             headers={"Content-Disposition": f"attachment; filename=absences_{nom_groupe}.xlsx"})
