"""Écrit base/schema.sql : le script SQL de création des tables PostgreSQL,
tiré directement de models.py (pas besoin que la base tourne).

    python -m outils.generer_schema
"""
from pathlib import Path

from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

import models

SORTIE = Path(__file__).resolve().parent.parent / "base" / "schema.sql"

lignes = [
    "-- Schéma de la base PostgreSQL du système de pointage NFC (SAE 5.B.01).",
    "-- Généré par outils/generer_schema.py depuis models.py : ne pas modifier à la main.",
    "-- Normalement inutile : le serveur crée les tables tout seul au démarrage (main.py).",
    "-- Usage manuel : psql -U <utilisateur> -d <base> -f base/schema.sql",
    "",
]
dialecte = postgresql.dialect()
for table in models.Base.metadata.sorted_tables:
    lignes.append(str(CreateTable(table).compile(dialect=dialecte)).strip() + ";")
    for index in sorted(table.indexes, key=lambda i: i.name or ""):
        lignes.append(str(CreateIndex(index).compile(dialect=dialecte)).strip() + ";")
    lignes.append("")

SORTIE.parent.mkdir(exist_ok=True)
SORTIE.write_text("\n".join(lignes), encoding="utf-8")
print(f"{len(models.Base.metadata.sorted_tables)} tables écrites dans {SORTIE}")
