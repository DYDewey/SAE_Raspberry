-- Schéma de la base PostgreSQL du système de pointage NFC (SAE 5.B.01).
-- Généré par outils/generer_schema.py depuis models.py : ne pas modifier à la main.
-- Normalement inutile : le serveur crée les tables tout seul au démarrage (main.py).
-- Usage manuel : psql -U <utilisateur> -d <base> -f base/schema.sql

CREATE TABLE cles_speciales (
	role VARCHAR(16) NOT NULL, 
	jeton VARCHAR(64) NOT NULL, 
	PRIMARY KEY (role)
);

CREATE TABLE enseignements (
	id SERIAL NOT NULL, 
	code_cours VARCHAR(32) NOT NULL, 
	libelle VARCHAR(128) NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (code_cours)
);
CREATE INDEX ix_enseignements_id ON enseignements (id);

CREATE TABLE etudiants (
	id SERIAL NOT NULL, 
	numero_etudiant VARCHAR(32) NOT NULL, 
	nom VARCHAR(64) NOT NULL, 
	prenom VARCHAR(64) NOT NULL, 
	id_scodoc VARCHAR(32), 
	PRIMARY KEY (id)
);
CREATE INDEX ix_etudiants_id ON etudiants (id);
CREATE UNIQUE INDEX ix_etudiants_numero_etudiant ON etudiants (numero_etudiant);

CREATE TABLE groupes (
	id SERIAL NOT NULL, 
	nom_groupe VARCHAR(16) NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (nom_groupe)
);
CREATE INDEX ix_groupes_id ON groupes (id);

CREATE TABLE pointages (
	uuid VARCHAR(36) NOT NULL, 
	nfc_uid VARCHAR(64) NOT NULL, 
	device_id VARCHAR(32) NOT NULL, 
	timestamp TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	id_seance INTEGER, 
	recu_le TIMESTAMP WITHOUT TIME ZONE, 
	id_prof INTEGER, 
	mode_sae BOOLEAN DEFAULT false NOT NULL, 
	PRIMARY KEY (uuid)
);
CREATE INDEX ix_pointages_id_seance ON pointages (id_seance);
CREATE INDEX ix_pointages_nfc_uid ON pointages (nfc_uid);
CREATE INDEX ix_pointages_timestamp ON pointages (timestamp);
CREATE INDEX ix_pointages_uuid ON pointages (uuid);

CREATE TABLE professeurs (
	id SERIAL NOT NULL, 
	nom VARCHAR(64) NOT NULL, 
	prenom VARCHAR(64) NOT NULL, 
	identifiant VARCHAR(64), 
	mot_de_passe VARCHAR(255), 
	jeton_cle VARCHAR(64), 
	secretaire BOOLEAN DEFAULT false NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (identifiant)
);
CREATE INDEX ix_professeurs_id ON professeurs (id);

CREATE TABLE salles (
	id SERIAL NOT NULL, 
	nom_salle VARCHAR(32) NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (nom_salle)
);
CREATE INDEX ix_salles_id ON salles (id);

CREATE TABLE scodoc_semestres (
	promo VARCHAR(8) NOT NULL, 
	id_semestre VARCHAR(32) NOT NULL, 
	titre VARCHAR(255) NOT NULL, 
	modifie_le TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (promo)
);

CREATE TABLE boitiers (
	device_id VARCHAR(32) NOT NULL, 
	token VARCHAR(64) NOT NULL, 
	id_prof INTEGER, 
	id_salle INTEGER, 
	derniere_synchro TIMESTAMP WITHOUT TIME ZONE, 
	mode_sae BOOLEAN DEFAULT false NOT NULL, 
	accueil BOOLEAN DEFAULT false NOT NULL, 
	id_prof_cle INTEGER, 
	cle_sae BOOLEAN DEFAULT false NOT NULL, 
	PRIMARY KEY (device_id), 
	FOREIGN KEY(id_prof) REFERENCES professeurs (id) ON DELETE SET NULL, 
	FOREIGN KEY(id_salle) REFERENCES salles (id) ON DELETE SET NULL, 
	FOREIGN KEY(id_prof_cle) REFERENCES professeurs (id) ON DELETE SET NULL
);
CREATE INDEX ix_boitiers_device_id ON boitiers (device_id);

CREATE TABLE cartes (
	nfc_uid VARCHAR(64) NOT NULL, 
	id_etudiant INTEGER NOT NULL, 
	PRIMARY KEY (nfc_uid), 
	UNIQUE (id_etudiant), 
	FOREIGN KEY(id_etudiant) REFERENCES etudiants (id)
);
CREATE INDEX ix_cartes_nfc_uid ON cartes (nfc_uid);

CREATE TABLE etudiant_groupe_association (
	etudiant_id INTEGER NOT NULL, 
	groupe_id INTEGER NOT NULL, 
	PRIMARY KEY (etudiant_id, groupe_id), 
	FOREIGN KEY(etudiant_id) REFERENCES etudiants (id) ON DELETE CASCADE, 
	FOREIGN KEY(groupe_id) REFERENCES groupes (id) ON DELETE CASCADE
);

CREATE TABLE justificatifs (
	id SERIAL NOT NULL, 
	id_etudiant INTEGER NOT NULL, 
	debut DATE NOT NULL, 
	fin DATE NOT NULL, 
	motif VARCHAR(255) NOT NULL, 
	cree_le TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(id_etudiant) REFERENCES etudiants (id) ON DELETE CASCADE
);
CREATE INDEX ix_justificatifs_id_etudiant ON justificatifs (id_etudiant);

CREATE TABLE presences_manuelles (
	id_seance INTEGER NOT NULL, 
	id_etudiant INTEGER NOT NULL, 
	statut VARCHAR(16) NOT NULL, 
	modifie_le TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id_seance, id_etudiant), 
	FOREIGN KEY(id_etudiant) REFERENCES etudiants (id) ON DELETE CASCADE
);

CREATE TABLE seances (
	id SERIAL NOT NULL, 
	uid_ical VARCHAR(255), 
	id_enseignement INTEGER NOT NULL, 
	id_groupe INTEGER NOT NULL, 
	id_salle INTEGER NOT NULL, 
	id_prof INTEGER NOT NULL, 
	date_debut TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	date_fin TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(id_enseignement) REFERENCES enseignements (id), 
	FOREIGN KEY(id_groupe) REFERENCES groupes (id), 
	FOREIGN KEY(id_salle) REFERENCES salles (id), 
	FOREIGN KEY(id_prof) REFERENCES professeurs (id)
);
CREATE INDEX ix_seances_id ON seances (id);
CREATE INDEX ix_seances_uid_ical ON seances (uid_ical);
