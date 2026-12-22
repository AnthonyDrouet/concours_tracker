# Concours Tracker — cahier des charges commun

Application locale, hébergée en conteneur Docker sur un NAS, pour suivre les jeux concours en ligne,
préremplir les formulaires (extension Chrome) et trier une boîte Gmail dédiée. Utilisateur : Anthony, usage PC, réseau local.
Langue de l'interface, des commentaires et de la doc : **français**.

## Principes non négociables
- **Préremplissage semi-automatique** : l'extension remplit les champs, l'utilisateur relit et clique lui-même sur « Valider ». Pas de soumission automatique, **aucun contournement de CAPTCHA**.
- **Scraping poli** : respecter robots.txt, User-Agent explicite, pause >= 2 s entre requêtes, une passe par jour, arrêt si 403/429. Pas de contournement.
- **Données personnelles locales** : profil et jetons Gmail uniquement dans le volume `/data`. Aucun service tiers.
- **Gmail** : portée minimale `gmail.modify` (lecture + libellés). Ne jamais supprimer ni envoyer de mail. Signaler les mails suspects, ne jamais cliquer sur des liens.
- Pas d'ouverture de port vers internet. Accès par clé API (`X-API-Key`) pour l'extension.

## Pile technique
- Python 3.12, FastAPI + Uvicorn, SQLite (stdlib `sqlite3`), Jinja2 + HTMX/JS léger pour l'UI (pas de build front), APScheduler pour les tâches.
- Scraping : `httpx` + `selectolax` ou `beautifulsoup4`. Gmail : `google-api-python-client`, `google-auth-oauthlib`.
- Tests : `pytest`. Chaque module doit avoir des tests qui tournent **sans réseau** (fixtures HTML / mocks).

## Arborescence (propriétaire de chaque dossier)
```
concours-app/
  SPEC.md, shared/schema.sql            (déjà écrits, lecture seule)
  app/            Agent A : FastAPI, UI, API, scheduler, db.py
  collector/      Agent B : package Python `collector`
  gmail_sorter/   Agent D : package Python `gmail_sorter`
  extension/      Agent C : extension Chrome Manifest V3
  Dockerfile, docker-compose.yml, requirements.txt, README.md, .env.example   Agent A
  tests/          chaque agent crée tests/test_<module>*.py
```
Un agent ne modifie **jamais** les fichiers d'un autre (sauf `requirements.txt`, où chacun ajoute ses lignes en fin de fichier avec un commentaire `# <module>`; Agent A le crée en premier avec le socle).

## Base de données
Voir `shared/schema.sql`. Chemin : variable d'env `DB_PATH` (défaut `/data/concours.db`). Dossier de données : `DATA_DIR` (défaut `/data`).
`app/db.py` (Agent A) expose `get_conn(db_path=None)` (row_factory=sqlite3.Row, foreign_keys ON) et `init_db()` qui exécute `shared/schema.sql`.
Les modules B et D reçoivent `db_path` en paramètre et ouvrent leurs propres connexions (ils ne dépendent pas de `app`).
Statuts de concours : `new | todo | played | waiting | won | lost | ignored`.

## Interfaces entre modules
### Collecteur (Agent B) — `collector/`
```python
# collector/run.py
def run_collect(db_path: str, *, max_days_back: int = 1, config: dict | None = None) -> dict:
    """Récupère les nouveaux concours de jeu-concours.biz, filtre, insère (INSERT OR IGNORE sur (source, source_id)).
    Retourne {"fetched": n, "inserted": n, "filtered_out": n, "errors": [..]}."""
```
- Source : https://www.jeu-concours.biz/ — pages quotidiennes `nouveaux-concours.html` (aujourd'hui) et `nouveaux-concours-JJ-MM-AAAA.html`; fiches `/concours/<id>.html`.
- Extraire pour chaque concours : id, url fiche, titre, organisateur, lot, mécanique, fréquence, note, obligation d'achat, date de fin, réponse (si affichée publiquement sans compte), lien de participation.
- **Filtres configurables** (lus dans `settings` clé `collector_filters`, JSON) : `mechanics` (liste autorisée), `exclude_purchase` (bool, défaut true), `min_rating` (défaut 0), `frequencies`, `keywords_include`, `keywords_exclude`, `max_new_per_run` (défaut 200). Valeurs par défaut sûres si absent.
- Un point d'entrée CLI : `python -m collector --db /data/concours.db --days 1 [--dry-run]`.
- Tester sur des fixtures HTML sauvegardées dans `tests/fixtures/` (Agent B récupère 2-3 pages réelles une seule fois pour les construire, sans insister si le réseau refuse; sinon fixtures synthétiques fidèles à la structure observée). Parseurs tolérants : une fiche illisible est comptée dans `errors`, jamais bloquante.

### Module Gmail (Agent D) — `gmail_sorter/`
```python
# gmail_sorter/sorter.py
def run_sort(db_path: str, data_dir: str, *, max_messages: int = 200, dry_run: bool = False) -> dict:
    """Classe les mails de la boîte dédiée. Retourne {"processed": n, "by_category": {...}, "suspicious": n, "linked": n}."""
```
- `gmail_sorter/auth_setup.py` : script CLI à lancer sur le PC (flux OAuth « installed app », ouvre le navigateur) : lit `credentials.json` (client OAuth fourni par l'utilisateur), écrit `token.json`, tous deux dans `DATA_DIR/gmail/`. `sorter.py` rafraîchit le jeton automatiquement.
- Libellés Gmail créés si absents : `Concours/Confirmation`, `Concours/Gagnant`, `Concours/Newsletter`, `Concours/Organisateur`, `Concours/Indésirable`, `Concours/Suspect`.
- Classification par règles transparentes (mots-clés, expéditeur, en-têtes `List-Unsubscribe`) dans `gmail_sorter/rules.py`, testable unitairement. Détection d'arnaque : demande de paiement/frais de livraison, RIB/carte, urgence, domaine expéditeur ≠ domaine des liens, raccourcisseurs d'URL, fautes typiques; motifs stockés dans `emails.suspicious_reasons`.
- Rattachement mail → concours : par organisateur/nom dans l'expéditeur ou l'objet; si trouvé, `contests.status` passe à `waiting` après une confirmation, `won` seulement pour un mail « gagnant » **non suspect** (sinon seulement signalé).
- Idempotent (table `emails.gmail_id` UNIQUE). `--dry-run` n'applique aucun libellé.

### API HTTP (Agent A) — consommée par l'extension (Agent C)
Toutes les routes `/api/*` exigent l'en-tête `X-API-Key` (valeur : env `API_KEY`). CORS ouvert pour `chrome-extension://*`.
```
GET    /api/health                      -> {"ok": true, "version": "..."}
GET    /api/profile                     -> {"civilite": "...", "nom": "...", ...}
PUT    /api/profile                     (corps JSON clé/valeur, remplace/merge)
GET    /api/contests?status=&q=&limit=&offset=&sort=ends_at|added_at|next_play_at
GET    /api/contests/{id}
PATCH  /api/contests/{id}               (status, notes, answer, participate_url, next_play_at)
POST   /api/contests/{id}/played        -> met status=played (ou waiting), last_played_at=now, calcule next_play_at selon frequency
GET    /api/contests/lookup?url=        -> concours dont participate_url/source_url correspond (domaine+chemin), sinon 404
GET    /api/stats                       -> compteurs par statut, à jouer aujourd'hui, fins dans 48 h
POST   /api/jobs/collect | /api/jobs/gmail_sort   (lancement manuel) ; GET /api/jobs (derniers job_runs)
```
Clés de profil standard : `civilite, prenom, nom, email, telephone, adresse, complement, code_postal, ville, pays, date_naissance`.

### UI web (Agent A) — pages
Tableau de bord (à jouer aujourd'hui, se terminent bientôt, stats), liste filtrable/triable des concours avec actions rapides (ouvrir, marquer joué, ignorer, gagné/perdu, note), page Profil, page Réglages (filtres collecteur, heure de passage), page Journal (job_runs + mails suspects). Sobre, lisible, thème clair/sombre auto, responsive.

### Planification (Agent A)
APScheduler dans le process FastAPI : `collect` chaque jour à 01:30 (Europe/Paris, `TZ` configurable), `gmail_sort` toutes les 2 h. Chaque exécution écrit dans `job_runs`. Si le module Gmail n'est pas configuré (pas de `token.json`), la tâche est ignorée proprement (statut explicite dans l'UI, pas d'erreur).

### Extension Chrome (Agent C) — `extension/`
Manifest V3, sans build (JS vanilla). Fonctions :
1. Popup : état de connexion (URL du serveur + clé API saisies dans les options, stockées dans `chrome.storage.local`), concours correspondant à l'onglet (via `/api/contests/lookup`), boutons « Préremplir », « Marquer joué », « Ignorer », affichage de la réponse connue.
2. Préremplissage : script de contenu injecté **à la demande** (permission `activeTab` + `scripting`, pas de `<all_urls>` permanent). Détecte les champs par `autocomplete`, `name`, `id`, `placeholder`, `label`, `type` (email, tel…) avec un dictionnaire FR/EN de synonymes; remplit en déclenchant `input`/`change` pour les frameworks; coche les cases civilité; **ne coche jamais** les cases de consentement/CGU/newsletter (surlignées pour que l'utilisateur décide); ne clique jamais sur envoyer. Surligne les champs remplis et les champs non reconnus.
3. Page d'options (URL serveur, clé, test de connexion). Icônes simples générées (PNG).
Autorisations hôte : seulement l'URL du serveur configurée (`optional_host_permissions`).

## Docker (Agent A)
- Un seul conteneur, image `python:3.12-slim`, utilisateur non-root, `EXPOSE 8080`, volume `/data`, `HEALTHCHECK` sur `/api/health`.
- `docker-compose.yml` : service `concours`, port `8080:8080`, volume `./data:/data`, `env_file: .env`, `restart: unless-stopped`, `TZ=Europe/Paris`.
- Image multi-architecture : documenter `docker buildx build --platform linux/amd64,linux/arm64`. Aucune dépendance native lourde.
- `.env.example` : `API_KEY`, `TZ`, `COLLECT_CRON`, `GMAIL_SORT_EVERY_HOURS`.
- `README.md` en français : installation sur NAS (Synology Container Manager / QNAP Container Station / compose en ligne de commande), configuration Gmail pas à pas (projet Google Cloud, écran de consentement, client OAuth « Application de bureau », `auth_setup.py`, copie de `token.json` dans `/data/gmail/`), installation de l'extension (mode développeur), sécurité (réseau local/VPN uniquement), sauvegarde du volume.

## Qualité attendue
Code lisible, typé, commenté en français, gestion d'erreurs explicite, logs via `logging`. Chaque agent termine en lançant ses tests (`pytest`) et en corrigeant jusqu'au vert, puis rédige un court compte rendu : fichiers créés, ce qui a été testé, ce qui **n'a pas** pu être testé (réseau, Gmail réel, navigateur), hypothèses faites.
