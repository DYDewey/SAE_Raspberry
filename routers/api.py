"""API appelée par les boîtiers Raspberry Pi (authentification par token)."""
import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

import models
from database import get_db
from services import ical, scan
from services.presences import trouver_seance
from services.temps import maintenant_paris, normaliser_uid, vers_heure_paris

router = APIRouter(prefix="/api/v1", tags=["API boîtiers"])


class PointageIn(BaseModel):
    uuid: str
    nfc_uid: str
    timestamp: str          # ISO 8601 en UTC, ex : "2026-10-07T11:20:00Z"
    # Clé USB branchée au moment du bip (prof.json) : facultatif.
    # Clé d'un prof : id_prof + jeton_cle ; clé SAE : mode="sae" + jeton_cle
    id_prof: int | None = None
    jeton_cle: str | None = None
    mode: str | None = None


class CleIn(BaseModel):
    id_prof: int | None = None
    mode: str | None = None          # "sae" pour la clé SAE
    jeton: str


class SyncIn(BaseModel):
    device_id: str
    batch: list[PointageIn] = []
    # Clé USB active sur le boîtier (prof.json), annoncée à chaque synchro
    cle: CleIn | None = None
    connexion: bool = False  # True au premier contact après un démarrage ou une coupure réseau


def prof_de_la_cle(db: Session, id_prof, jeton, cache: dict):
    """Renvoie id_prof si le jeton de la clé USB est le bon, sinon None
    (clé regénérée, fausse clé...) : le bip est alors rattaché comme avant."""
    if not id_prof or not jeton:
        return None
    if id_prof not in cache:
        prof = db.get(models.ProfesseurDB, id_prof)
        cache[id_prof] = prof.jeton_cle if prof else None
    attendu = cache[id_prof]
    return id_prof if attendu and secrets.compare_digest(jeton, attendu) else None


def cle_sae_valide(db: Session, mode, jeton) -> bool:
    if mode != "sae" or not jeton:
        return False
    cle = db.get(models.CleSpecialeDB, "sae")
    return bool(cle and secrets.compare_digest(jeton, cle.jeton))


def appliquer_cle(db: Session, boitier, id_prof_cle, cle_sae: bool):
    """Nouvelle clé USB détectée sur le boîtier : elle règle le boîtier comme dans
    Configuration (seulement au changement de clé : un réglage fait ensuite à la main
    dans le site n'est pas écrasé à chaque synchro).
    - clé d'un prof : ce prof, ni SAE ni accueil ;
    - clé du secrétariat : ce prof + accueil (enregistrement des cartes) ;
    - clé SAE : mode SAE, ni prof ni accueil."""
    boitier.id_prof_cle, boitier.cle_sae = id_prof_cle, cle_sae
    if id_prof_cle:
        prof = db.get(models.ProfesseurDB, id_prof_cle)
        boitier.id_prof = id_prof_cle
        boitier.accueil = bool(prof.secretaire)
        boitier.mode_sae = False
        print(f"Boîtier {boitier.device_id} : clé de {prof.prenom} {prof.nom}"
              f"{' (secrétariat)' if prof.secretaire else ''}.")
    elif cle_sae:
        boitier.mode_sae, boitier.accueil, boitier.id_prof = True, False, None
        print(f"Boîtier {boitier.device_id} : clé SAE.")


def reglages_boitier(db: Session, boitier) -> dict:
    """Ce que le boîtier doit savoir de sa configuration dans le site.
    accueil : il sert à enregistrer les cartes (une carte inconnue n'allume pas la LED rouge)."""
    prof = db.get(models.ProfesseurDB, boitier.id_prof) if boitier.id_prof else None
    return {
        "id_prof": boitier.id_prof,
        "prof": f"{prof.prenom} {prof.nom}".strip() if prof else None,
        "accueil": bool(boitier.accueil or (prof and prof.secretaire)),
        "mode_sae": bool(boitier.mode_sae),
    }


@router.get("/status")
def statut():
    return {"status": "ok", "server_time_utc": datetime.now(timezone.utc).isoformat()}


@router.post("/sync")
def synchroniser(payload: SyncIn, authorization: str = Header(None), db: Session = Depends(get_db)):
    """Reçoit un lot de pointages d'un boîtier.
    En-tête obligatoire : Authorization: Bearer <token du boîtier>
    (affiché dans Configuration > Boîtiers)."""
    boitier = db.query(models.BoitierDB).filter(models.BoitierDB.device_id == payload.device_id).first()
    token = (authorization or "").removeprefix("Bearer ").strip()
    if not boitier or not secrets.compare_digest(token, boitier.token):
        # 401 : le boîtier garde ses pointages en local et réessaiera plus tard
        print(f"Synchro refusée : boîtier {payload.device_id!r} "
              f"{'inconnu' if not boitier else 'avec un mauvais token'}.")
        raise HTTPException(status_code=401, detail="Boîtier inconnu ou token invalide")

    if payload.connexion:
        # Le boîtier vient de (re)trouver le réseau : on remet l'EDT à jour en arrière-plan
        ical.synchroniser_en_fond(f"connexion de {boitier.device_id}")

    recu_le = maintenant_paris()
    # Un "Scanner la carte" attend un bip de CE boîtier : le boîtier affiche alors
    # le signal d'enrôlement (LED bleue) au lieu du rouge "carte inconnue"
    enrolement = scan.en_attente(boitier.device_id)
    confirmes, rejetes = [], []
    jetons = {}                                  # jeton de clé par prof, lu une fois par lot
    id_prof_cle = prof_de_la_cle(db, payload.cle.id_prof, payload.cle.jeton, jetons) if payload.cle else None
    cle_sae = bool(payload.cle and cle_sae_valide(db, payload.cle.mode, payload.cle.jeton))
    if (id_prof_cle, cle_sae) != (boitier.id_prof_cle, bool(boitier.cle_sae)):
        appliquer_cle(db, boitier, id_prof_cle, cle_sae)
    for item in payload.batch:
        if db.get(models.PointageDB, item.uuid):
            confirmes.append(item.uuid)          # déjà reçu (idempotence)
            continue
        try:
            t = vers_heure_paris(item.timestamp)
        except ValueError:
            rejetes.append(item.uuid)            # date illisible : inutile de le renvoyer
            confirmes.append(item.uuid)
            continue

        uid = normaliser_uid(item.nfc_uid)
        id_prof = prof_de_la_cle(db, item.id_prof, item.jeton_cle, jetons)
        sae = cle_sae_valide(db, item.mode, item.jeton_cle)
        if (id_prof or sae) and (id_prof, sae) == (id_prof_cle, cle_sae):
            # Bip fait avec la clé encore branchée : il suit le réglage actuel du boîtier
            # (Configuration), pour qu'une modification faite dans le site s'applique
            # tout de suite. Un bip fait hors ligne avec une autre clé garde sa clé.
            id_prof, sae = None, False
        seance = trouver_seance(db, boitier, uid, t, id_prof, sae)
        db.add(models.PointageDB(
            uuid=item.uuid, nfc_uid=uid, device_id=boitier.device_id, timestamp=t,
            id_seance=seance.id if seance else None, recu_le=recu_le, id_prof=id_prof, mode_sae=sae,
        ))
        db.flush()                               # repère un uuid présent deux fois dans le lot
        confirmes.append(item.uuid)

    boitier.derniere_synchro = recu_le
    db.commit()
    print(f"Boîtier {boitier.device_id} : {len(confirmes)} pointage(s) synchronisé(s).")
    return {
        "status": "success",
        "synced_uuids": list(dict.fromkeys(confirmes)),
        "rejected_uuids": rejetes,
        "server_time_utc": datetime.now(timezone.utc).isoformat(),
        "enrolement": enrolement and bool(payload.batch),
        # Le boîtier garde cette liste en local : une carte absente allume la LED rouge
        "cartes_connues": [uid for (uid,) in db.query(models.CarteDB.nfc_uid).all()],
        # Réglage actuel (Configuration) : le boîtier l'applique dès la synchro suivante
        "reglages": reglages_boitier(db, boitier),
    }
