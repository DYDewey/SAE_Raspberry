# Système de pointage par badge NFC (SAE5.B.01)

Serveur et interface d'administration du système de pointage des étudiants : les boîtiers Raspberry Pi envoient les bips de cartes NFC, le serveur les rattache aux cours de l'emploi du temps et calcule les présences, retards et absences.

## Documentation

* [Architecture et choix techniques](docs/architecture.md)
* [Installation et utilisation](docs/installation.md)
* [Résultats des tests](docs/tests.md)
* [Analyse des performances (PC et Raspberry Pi)](docs/performances.md)
* **Tutoriels** (aussi dans le site : menu <kbd>?</kbd> Aide) : [enseignant](static/aide/tuto_enseignant.pdf) · [secrétariat](static/aide/tuto_secretariat.pdf) · [administrateur](static/aide/tuto_administrateur.pdf) — [comment les régénérer](docs/tutos/README.md)
* [Réflexion sur le matériel et devis (PDF)](docs/materiel_devis.pdf)
* [Plaquette de présentation (PDF)](docs/promotion.pdf)
* [Schéma SQL de la base](base/schema.sql) · déploiement Windows : `deployer_serveur.bat` · boîtier : `boitier/installer.sh`

---

## Stack technique

* **Back-end :** FastAPI (Python), SQLAlchemy, PostgreSQL
* **Interface :** Jinja2, Bootstrap 5, Bootstrap Icons
* **Emploi du temps :** flux iCal de l'université (`icalendar`)
* **Exports :** Pandas et Openpyxl (Excel)

## Fonctionnalités

* **Tableau de bord :** cours du jour avec le nombre de présents, taux de présence sur 7 jours, état des boîtiers, derniers pointages.
* **Emploi du temps en grille semaine :** choix de la classe (les CM de la promo sont inclus), filtres professeur et salle, navigation entre les semaines, présents/inscrits sur chaque cours. Un clic sur un cours ouvre la feuille d'émargement (présent / en retard / absent, heures d'arrivée et de sortie, export Excel).
* **Étudiants :** import de la liste de la scolarité (NOM, PRENOM, PARCOURS, ANNEE, TD, TP, sans numéro : numéros provisoires remplacés par les vrais au prochain import) ou d'un fichier numero / nom / prenom / groupe, multi-groupes, association des cartes NFC (lecteur USB), recherche.
* **Suivi des absences :** bilan par classe et par période, fiche individuelle avec l'historique, exports Excel, feuille ScoDoc.
* **Absences justifiées :** justificatif sur une période (certificat médical…) saisi sur la fiche étudiant ; les absences couvertes sont marquées « Justifiée » dans les stats et les exports.
* **Configuration :** boîtiers (professeur attitré, token), salles, groupes, purge RGPD de fin d'année.
* **Connexion administrateur** obligatoire pour toute l'interface.

---

## Organisation du code

```
main.py              point d'entrée : crée l'application et branche les routes
config.py            paramètres lus dans le .env
database.py          connexion à PostgreSQL
models.py            tables + mise à jour automatique du schéma
web.py               outils des pages : templates, messages, connexion obligatoire

services/            logique métier (sans HTML, testable seule)
  temps.py           dates (UTC -> heure de Paris), format des UID NFC
  presences.py       rattachement pointage -> cours, calcul des présences
  ical.py            import de l'emploi du temps
  etudiants.py       import Excel, association des cartes
  export.py          génération des fichiers Excel

routers/             une partie de l'interface par fichier
  api.py             API des boîtiers (/api/v1/...)
  auth.py            connexion / déconnexion
  tableau_de_bord.py page d'accueil
  edt.py             emploi du temps et émargement
  etudiants.py       étudiants, fiche individuelle, suivi des absences
  professeurs.py     professeurs
  configuration.py   boîtiers, salles, groupes, RGPD

templates/           pages HTML (toutes héritent de base.html)
static/              CSS et JavaScript
```

---

## Installation et lancement

```bash
git clone https://github.com/DYDewey/SAE_Raspberry
cd SAE_Backend
python -m venv venv
venv\Scripts\activate            # Windows  (Linux/Mac : source venv/bin/activate)
pip install -r requirements.txt

docker compose up -d             # PostgreSQL
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

Puis ouvrir http://localhost:8000. `--host 0.0.0.0` permet aux boîtiers du réseau de joindre le serveur.
Les tables manquantes sont créées au démarrage et les tables existantes mises à jour automatiquement.

### Fichier `.env`

| Variable | Rôle | Défaut |
|---|---|---|
| `DB_USER`, `DB_PASSWORD`, `DB_NAME` | Connexion PostgreSQL | — |
| `DB_HOST`, `DB_PORT` | Adresse de PostgreSQL | `localhost`, `5432` |
| `ADMIN_USER`, `ADMIN_PASSWORD` | Compte de l'interface d'administration | `admin` / `admin` |
| `SECRET_KEY` | Clé de signature des sessions (une longue chaîne aléatoire) | générée une fois et gardée dans `.secret_key` |
| `RETARD_TOLERANCE_MIN` | Minutes après le début avant d'être « En retard » | `15` |
| `SEUIL_RISQUE` | Taux de présence (%) sous lequel un étudiant est « à risque » | `80` |
| `AVANCE_POINTAGE_MIN` | Minutes avant le début où un bip est déjà accepté | `15` |
| `ICAL_URL` | Lien iCal ADE de l'emploi du temps | — (obligatoire pour la synchro) |
| `ICAL_SEMAINES` | Semaines importées à chaque synchro | `4` |
| `BOITIER_EN_LIGNE_MIN` | Délai après lequel un boîtier est affiché hors ligne | `1` |

Pour générer une `SECRET_KEY` : `python -c "import secrets; print(secrets.token_hex(32))"`

### Sauvegarde et restauration de la base

Les données vivent dans le volume Docker `postgres_data_v2`. Pour les sauvegarder (fonctionne sous Windows comme sous Linux) :

```bash
docker exec sae_postgres_neuf sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f /tmp/sauvegarde.dump'
docker cp sae_postgres_neuf:/tmp/sauvegarde.dump ./sauvegarde_2026-10-23.dump
```

Pour restaurer (⚠ remplace les données actuelles) :

```bash
docker cp ./sauvegarde_2026-10-23.dump sae_postgres_neuf:/tmp/sauvegarde.dump
docker exec sae_postgres_neuf sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner /tmp/sauvegarde.dump'
```

Le fichier `.dump` contient des données personnelles : le garder hors du dépôt (il est dans `.gitignore`) et sur un support sûr.
Côté boîtier, les bips non envoyés restent dans sa base SQLite locale tant que le serveur n'a pas confirmé leur réception.
Les exports Excel (absences, fiche étudiant, émargement de séance) servent d'export lisible pour l'administration.

---

## Boîtiers Raspberry Pi

1. Dans **Configuration > Boîtiers**, créer le boîtier (identifiant, professeur attitré, salle de repli).
2. Recopier son **token** dans le `.env` du boîtier. Un boîtier inconnu ou avec un mauvais token est refusé (401) : il garde ses pointages en local et réessaie plus tard.

### API de synchronisation

`POST /api/v1/sync` avec l'en-tête `Authorization: Bearer <token>` :

```json
{
  "device_id": "RPI-001",
  "batch": [
    {"uuid": "3f2b…", "nfc_uid": "10D65D56", "timestamp": "2026-10-07T06:02:11Z"}
  ]
}
```

Réponse : `{"status": "success", "synced_uuids": [...], "rejected_uuids": [...], "server_time_utc": "..."}`.
Le boîtier marque comme synchronisés les pointages dont l'uuid est dans `synced_uuids`. Renvoyer un pointage déjà reçu est sans effet (idempotence).
`GET /api/v1/status` permet au boîtier de vérifier que le serveur répond.

### Règles de calcul

* **Heures :** le boîtier envoie de l'UTC ; le serveur stocke tout en heure de Paris (heure d'été/hiver gérée).
* **UID NFC :** hexadécimal majuscule sans séparateur (`10:d6:5d:56` → `10D65D56`), à l'enrôlement comme au pointage.
* **Rattachement :** un bip est relié au cours du professeur du boîtier qui couvre l'heure du bip (dès 15 min avant le début). À défaut, la salle du boîtier est utilisée.
* **Statut :** premier bip avant début + 15 min → *Présent*, après → *En retard*, aucun bip → *Absent*. Le dernier bip est l'heure de *Sortie*. Les créneaux qui se suivent (8h-9h30 + 9h30-11h) forment un seul cours.
* **Bilans d'absences :** un étudiant sans badge est compté absent 15 min après le début du cours, et passe en retard s'il badge ensuite.
* **Absences justifiées :** une absence dont le jour est couvert par un justificatif est justifiée (un retard ne l'est jamais). Le taux de présence ne change pas ; l'alerte « à risque » (sous `SEUIL_RISQUE` = 80 %) ne compte que les absences non justifiées.
* **Synchro EDT :** les cours sont mis à jour via l'UID iCal (leurs identifiants ne changent pas) et les pointages sont recalculés.
