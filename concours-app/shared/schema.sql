-- Schéma SQLite partagé par tous les modules. NE PAS modifier sans mettre à jour SPEC.md.
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS contests (
  id                INTEGER PRIMARY KEY AUTOINCREMENT,
  source            TEXT NOT NULL,              -- ex: 'jeu-concours.biz'
  source_id         TEXT NOT NULL,              -- ex: '485567' (unique par source)
  source_url        TEXT NOT NULL,              -- fiche sur le site de référencement
  participate_url   TEXT,                       -- lien de participation (organisateur) si connu
  title             TEXT NOT NULL,
  organizer         TEXT,
  prize             TEXT,
  mechanic          TEXT,                       -- tirage_au_sort | instant_gagnant | test_produit | creatif | score | reseau_social | mail | autre
  frequency         TEXT,                       -- unique | quotidien | hebdomadaire | mensuel
  categories        TEXT,                       -- ',instagram,tirage_au_sort,' (NULL = non renseigné, ',' = vide choisi par l'utilisateur)
  rating            REAL,                       -- note du site (0-6)
  requires_purchase INTEGER NOT NULL DEFAULT 0, -- 0/1
  ends_at           TEXT,                       -- ISO 8601 date (YYYY-MM-DD)
  added_at          TEXT NOT NULL,              -- ISO 8601, date d'ajout sur le site ou d'import
  answer            TEXT,                       -- réponse à la question du concours si fournie
  status            TEXT NOT NULL DEFAULT 'new',-- new | todo | played | waiting | won | lost | ignored
  notes             TEXT,
  last_played_at    TEXT,                       -- ISO 8601
  next_play_at      TEXT,                       -- ISO 8601, calculé pour quotidien/hebdo/mensuel
  created_at        TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at        TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (source, source_id)
);
CREATE INDEX IF NOT EXISTS idx_contests_status ON contests(status);
CREATE INDEX IF NOT EXISTS idx_contests_ends   ON contests(ends_at);

-- Profil utilisé par l'extension pour préremplir (clé/valeur : nom, prenom, email, adresse, cp, ville, telephone, civilite, date_naissance...)
CREATE TABLE IF NOT EXISTS profile (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

-- Réglages (filtres du collecteur, planification, etc.), valeurs en JSON
CREATE TABLE IF NOT EXISTS settings (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

-- Mails analysés par le module Gmail
CREATE TABLE IF NOT EXISTS emails (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  gmail_id     TEXT NOT NULL UNIQUE,
  thread_id    TEXT,
  contest_id   INTEGER REFERENCES contests(id) ON DELETE SET NULL,
  category     TEXT NOT NULL,                   -- confirmation | gagnant | newsletter | organisateur | indesirable | autre
  suspicious   INTEGER NOT NULL DEFAULT 0,      -- 1 = signes d'arnaque
  suspicious_reasons TEXT,                      -- JSON liste de motifs
  sender       TEXT,
  subject      TEXT,
  received_at  TEXT,
  processed_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_emails_contest ON emails(contest_id);

-- Journal des exécutions des tâches planifiées
CREATE TABLE IF NOT EXISTS job_runs (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  job         TEXT NOT NULL,                    -- collect | gmail_sort
  started_at  TEXT NOT NULL,
  finished_at TEXT,
  ok          INTEGER,
  stats       TEXT                              -- JSON
);
