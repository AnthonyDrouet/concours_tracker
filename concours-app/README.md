# Concours Tracker

Application **locale** (conteneur Docker sur un NAS) pour suivre les jeux concours en ligne :

- collecte quotidienne des nouveaux concours (jeu-concours.biz), filtrés selon vos critères ;
- interface web : tableau de bord, liste des concours, profil, réglages, journal ;
- extension Chrome qui **préremplit** les formulaires (vous relisez et cliquez vous-même sur « Valider » ; aucun contournement de CAPTCHA) ;
- tri d'une boîte Gmail **dédiée** aux concours (libellés, détection des mails suspects ; rien n'est jamais supprimé ni envoyé).

Tout reste chez vous : profil, base SQLite et jetons Gmail vivent dans le volume `/data`.

## Sommaire

1. [Installation sur le NAS](#1-installation-sur-le-nas)
2. [Première connexion](#2-première-connexion)
3. [Configuration de Gmail pas à pas](#3-configuration-de-gmail-pas-à-pas)
4. [Extension Chrome](#4-extension-chrome)
5. [Fonctionnement et planification](#5-fonctionnement-et-planification)
6. [Sécurité](#6-sécurité)
7. [Sauvegarde](#7-sauvegarde)
8. [API HTTP](#8-api-http)
9. [Développement et tests](#9-développement-et-tests)
10. [Dépannage](#10-dépannage)

---

## 0. Dockhand (ou tout gestionnaire sans accès aux fichiers du NAS)

Le `docker-compose.yml` fourni est **autonome** : pas de `.env`, pas de dossier `data/` à créer, les données vivent dans le volume nommé `concours_data`. Une seule chose est nécessaire : que l'image vienne de quelque part, puisque Dockhand ne peut pas construire depuis un dossier que vous ne voyez pas.

1. Créez un dépôt GitHub (privé ou public) et envoyez-y tout le contenu du projet (le dossier `.github/workflows/docker.yml` inclus).
2. À chaque envoi sur la branche `main`, GitHub construit l'image (amd64 + arm64) et la publie sur `ghcr.io/<votre-compte>/concours-tracker:latest`. Si le dépôt est privé, l'image l'est aussi : ajoutez dans Dockhand un registre `ghcr.io` avec un jeton GitHub ayant le droit `read:packages`.
3. Dans Dockhand, créez une stack, collez le contenu de `docker-compose.yml` et remplacez `OWNER` par votre compte GitHub (en minuscules). Variante sans registre : décommentez `build.context` (adresse Git du dépôt) à la place de `image:`.
4. Démarrez la stack, puis ouvrez les **logs du conteneur** : la ligne « Clé API générée au premier démarrage » contient la clé d'accès. Notez-la (extension et page de connexion). Pour imposer votre propre clé, décommentez `API_KEY` dans la stack.
5. Connectez-vous sur `http://<ip-du-nas>:8080`. Les fichiers Gmail (`token.json`, `credentials.json`) s'envoient depuis *Réglages > Connexion Gmail* : aucun accès au volume nécessaire.

Les sections 1 à 3 ci-dessous (fichier `.env`, dossier `data/`, copie manuelle de `token.json`) ne concernent que l'installation en ligne de commande.

## 1. Installation sur le NAS

Prérequis : Docker avec Compose (Synology *Container Manager*, QNAP *Container Station*, ou Docker en ligne de commande).

### Fichiers de configuration

1. Copiez le dossier du projet sur le NAS (par exemple `/volume1/docker/concours-app`).
2. Créez le fichier `.env` à partir du modèle et choisissez une clé d'accès :

   ```bash
   cp .env.example .env
   python3 -c "import secrets; print(secrets.token_urlsafe(32))"   # génère une clé
   # collez-la dans .env : API_KEY=...
   ```

3. Créez le dossier de données et donnez-le à l'utilisateur du conteneur (variables `PUID`/`PGID` du `.env`, 1000 par défaut ; la commande `id` vous donne les vôtres) :

   ```bash
   mkdir -p data && chown 1000:1000 data
   ```

### Option A : Docker Compose en ligne de commande (SSH)

```bash
cd /volume1/docker/concours-app
docker compose up -d --build
docker compose logs -f
```

### Option B : Synology Container Manager

1. *Projet* > *Créer* ; nom `concours-tracker` ; chemin = le dossier du projet.
2. Source : utiliser le `docker-compose.yml` existant. Le fichier `.env` du dossier est lu automatiquement.
3. Lancez le projet ; l'image est construite sur le NAS.

### Option C : QNAP Container Station

1. *Applications* > *Créer* (application Compose) ; collez le contenu de `docker-compose.yml` ; adaptez `env_file` ou saisissez les variables du `.env` dans l'éditeur.
2. Le contexte de build étant le dossier du projet, construisez l'image en SSH (`docker compose build`) puis lancez l'application depuis l'interface.

### Image multi-architecture (NAS ARM ou x86)

Les dépendances sont toutes en Python pur ou disposent de roues pour les deux architectures. Pour construire une image pour les deux (sur un PC, avec `buildx`) :

```bash
docker buildx build --platform linux/amd64,linux/arm64 -t concours-tracker:latest .
# ajoutez --push avec un registre, ou --load pour une seule architecture
```

### Variables d'environnement (`.env`)

| Variable | Rôle | Défaut |
|---|---|---|
| `API_KEY` | Clé d'accès à l'API et à l'interface. **Obligatoire** : sans elle tout accès est refusé. | – |
| `TZ` | Fuseau horaire (planification, dates affichées) | `Europe/Paris` |
| `COLLECT_CRON` | Cron (5 champs) de la collecte | `30 1 * * *` |
| `GMAIL_SORT_EVERY_HOURS` | Période du tri Gmail, en heures | `2` |
| `PUID` / `PGID` | UID/GID de l'utilisateur du conteneur (propriétaire de `./data`) | `1000` |

L'heure de collecte et la période du tri Gmail peuvent aussi se régler dans l'interface (*Réglages*) ; ce réglage a alors priorité sur le `.env`.

## 2. Première connexion

Ouvrez `http://ADRESSE-DU-NAS:8080/` depuis un PC du réseau local, puis saisissez la clé `API_KEY`. Un cookie de session (30 jours) est alors posé.

1. **Profil** : renseignez vos informations (civilité `M` ou `Mme`, nom, adresse...). Elles servent uniquement à l'extension.
2. **Réglages** : choisissez les filtres de collecte (mécaniques, fréquences, achat obligatoire, note minimale, mots-clés).
3. **Journal** > *Lancer maintenant* pour tester la collecte sans attendre la nuit.

## 3. Configuration de Gmail pas à pas

Utilisez une adresse Gmail **dédiée aux concours** : le module classe les mails de la boîte qu'on lui autorise.
Le module demande uniquement la portée `gmail.modify` (lecture + pose de libellés). Il ne supprime ni n'envoie jamais de mail.

L'autorisation se fait **une fois, sur un PC** (le NAS n'a pas de navigateur), puis le jeton est copié sur le NAS.

1. **Projet Google Cloud** : allez sur <https://console.cloud.google.com/>, créez un projet (ex. « Concours Tracker »).
2. **Activer l'API** : *API et services* > *Bibliothèque* > « Gmail API » > *Activer*.
3. **Écran de consentement OAuth** : *API et services* > *Écran de consentement OAuth* ; type d'utilisateur « Externe » ; renseignez le nom de l'application et votre adresse ; dans *Utilisateurs de test*, ajoutez l'adresse Gmail dédiée. (Laissé en mode « Test », le jeton expire au bout de 7 jours ; pour un usage durable, passez l'application en « En production » : pas de vérification Google nécessaire pour un usage personnel, un avertissement « application non validée » s'affichera simplement au consentement.)
4. **Identifiants** : *Identifiants* > *Créer des identifiants* > *ID client OAuth* > type **Application de bureau**. Téléchargez le JSON et renommez-le `credentials.json`.
5. **Autorisation sur le PC** (Python 3.12 avec les dépendances du projet) :

   ```bash
   pip install -r requirements.txt
   mkdir -p data/gmail && cp credentials.json data/gmail/
   python -m gmail_sorter.auth_setup --data-dir ./data
   ```

   Le navigateur s'ouvre : connectez-vous avec la boîte dédiée et acceptez. Le fichier `data/gmail/token.json` est créé.
6. **Copie sur le NAS** : placez `token.json` (et `credentials.json`, nécessaire au rafraîchissement) dans `data/gmail/` du dossier du projet sur le NAS (`/data/gmail/` dans le conteneur), puis `chown -R 1000:1000 data/gmail`. Ces fichiers sont des secrets : ne les partagez pas.
7. Dans l'interface, *Journal* : la tâche « Tri de la boîte Gmail » passe de « Ignorée » à « Disponible ». Lancez-la manuellement pour vérifier.

Libellés créés automatiquement : `Concours/Confirmation`, `Concours/Gagnant`, `Concours/Newsletter`, `Concours/Organisateur`, `Concours/Indésirable`, `Concours/Suspect`.
Un mail « gagnant » **suspect** (demande de paiement, RIB, lien raccourci, domaine incohérent...) n'est jamais compté comme une victoire : il est signalé dans *Journal* > *Mails suspects*. Ne cliquez sur aucun lien de ces messages.

Tant que `token.json` est absent, la tâche Gmail est simplement ignorée (statut visible dans l'interface), sans erreur.

## 4. Extension Chrome

1. Dans Chrome : `chrome://extensions` > activez le **mode développeur**.
2. *Charger l'extension non empaquetée* > sélectionnez le dossier `extension/` du projet.
3. Ouvrez les **options** de l'extension : URL du serveur (`http://ADRESSE-DU-NAS:8080`) et clé `API_KEY` ; *Tester la connexion*. Chrome demande alors l'autorisation d'accès à ce seul serveur.
4. Sur la page d'un concours : icône de l'extension > *Préremplir*. Les champs reconnus sont surlignés ; les cases de consentement/CGU/newsletter ne sont **jamais** cochées. Vous relisez, résolvez vous-même tout CAPTCHA et cliquez sur « Valider ».
5. *Marquer joué* met à jour le suivi (statut, prochaine date de participation selon la fréquence).

## 5. Fonctionnement et planification

- **Collecte** (`collect`) : chaque jour à 01:30 (`TZ`), lit les nouveautés de jeu-concours.biz en respectant robots.txt (pause >= 2 s entre requêtes, arrêt sur 403/429). Les nouveaux concours arrivent au statut `Nouveau`.
- **Tri Gmail** (`gmail_sort`) : toutes les 2 h si Gmail est configuré.
- Chaque exécution est inscrite dans le **Journal** (en cours / OK / ignorée / erreur, avec les compteurs). Une exécution interrompue par un redémarrage est marquée en erreur au démarrage suivant.
- **Statuts** : `new` (Nouveau), `todo` (À jouer), `played` (Joué), `waiting` (En attente du résultat), `won`, `lost`, `ignored`.
- **« Joué »** : `last_played_at` = maintenant ; `next_play_at` = lendemain (quotidien), +7 jours (hebdomadaire), +1 mois (mensuel). Un concours récurrent reste `played` et revient dans « À jouer aujourd'hui » à l'échéance ; un concours à participation unique (ou dont la prochaine date dépasse la fin) passe `waiting`.
- **Tableau de bord** : « À jouer aujourd'hui » = statut `À jouer` + concours `Joué` dont la date est échue (hors concours terminés) ; « Fin sous 48 h » = concours `Nouveau/À jouer/Joué` finissant dans les 2 jours.

## 6. Sécurité

- **Réseau local ou VPN uniquement.** Ne redirigez jamais le port 8080 depuis votre box vers internet, ne l'exposez pas via un reverse proxy public. Pour un accès à distance, utilisez le VPN du NAS.
- Le trafic est en HTTP clair sur le réseau local : la clé circule en clair sur ce réseau. Si le réseau n'est pas de confiance, placez l'application derrière un reverse proxy HTTPS du NAS (accès local).
- Choisissez une `API_KEY` longue et aléatoire ; changer la clé déconnecte toutes les sessions. Cinq clés erronées d'affilée bloquent la connexion 5 minutes pour l'adresse concernée.
- L'API n'accepte que l'en-tête `X-API-Key` ; le CORS n'autorise que les origines `chrome-extension://`.
- Le conteneur tourne en utilisateur non-root. Profil et jetons Gmail ne quittent pas le volume `/data` ; aucun service tiers n'est appelé hormis jeu-concours.biz et Gmail (si configuré).
- Le fichier `.env` et `data/` ne doivent jamais être publiés ni versionnés.

## 7. Sauvegarde

Tout l'état est dans le dossier `data/` (volume `/data`) : `concours.db` (SQLite en mode WAL), `gmail/` (jetons).

```bash
# Sauvegarde à chaud cohérente de la base
docker compose exec concours python -c "import sqlite3; s=sqlite3.connect('/data/concours.db'); d=sqlite3.connect('/data/backup.db'); s.backup(d)"
# ou : arrêt court, copie du dossier, redémarrage
docker compose stop && tar czf concours-data-$(date +%F).tgz data && docker compose start
```

Programmez cette copie avec la sauvegarde du NAS (Hyper Backup, etc.) ; chiffrez-la : elle contient votre profil et vos jetons Gmail. Pour restaurer, remettez le dossier `data/` et relancez.

## 8. API HTTP

Toutes les routes `/api/*` exigent l'en-tête `X-API-Key`. Réponses en JSON.

| Route | Rôle |
|---|---|
| `GET /api/health` | `{"ok": true, "version": "..."}` |
| `GET /api/profile` · `PUT /api/profile` | lecture / fusion du profil (valeur vide = suppression de la clé) |
| `GET /api/contests?status=&q=&limit=&offset=&sort=` | **tableau** de concours ; `status` accepte plusieurs valeurs séparées par des virgules ; `sort` = `ends_at`, `added_at` (défaut) ou `next_play_at` ; total dans l'en-tête `X-Total-Count` |
| `GET /api/contests/{id}` | un concours |
| `PATCH /api/contests/{id}` | modifie `status`, `notes`, `answer`, `participate_url` (http/https), `next_play_at` |
| `POST /api/contests/{id}/played` | marque comme joué et calcule `next_play_at` |
| `GET /api/contests/lookup?url=` | concours dont `participate_url`/`source_url` correspond (domaine sans `www.` + chemin, requête et ancre ignorées) ; 404 sinon |
| `GET /api/stats` | `{"by_status": {...}, "total", "to_play_today", "ending_48h"}` |
| `GET /api/jobs` | `{"runs": [derniers job_runs], "modules": {disponibilité}}` |
| `POST /api/jobs/collect` · `/api/jobs/gmail_sort` | lancement manuel asynchrone (202, ou 409 si déjà en cours) |

Erreurs : 401 clé absente/invalide, 503 clé non configurée côté serveur, 404 introuvable, 422 valeur refusée.

## 9. Développement et tests

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
pytest                                   # tous les tests, sans réseau
pytest tests/test_app_api.py tests/test_app_ui.py   # tests de ce module

# Lancement local
API_KEY=dev DATA_DIR=./data DB_PATH=./data/concours.db uvicorn app.main:app --reload --port 8080
```

`SCHEDULER_ENABLED=0` désactive le planificateur (utilisé par les tests). Disposition du code : `app/` (FastAPI, UI Jinja2, planificateur, `db.py`), `collector/`, `gmail_sorter/`, `extension/`, `shared/schema.sql` (schéma SQLite partagé).

## 10. Dépannage

- **401 sur l'API / la connexion échoue** : vérifiez que `API_KEY` du `.env` est identique côté extension, et redémarrez le conteneur après un changement du `.env`.
- **Conteneur « unhealthy »** : `API_KEY` absente du `.env` (le contrôle de santé utilise la clé).
- **`unable to open database file`** : le dossier `data/` n'appartient pas à `PUID:PGID` (`chown 1000:1000 data`).
- **Collecte « Erreur » avec 403/429** : le site a refusé la requête ; l'application s'arrête volontairement, ne la relancez pas en boucle. Détails dans *Journal*.
- **Gmail « Ignorée »** : `token.json` absent de `data/gmail/` (étape 6).
- **Heures décalées** : vérifiez `TZ`.
