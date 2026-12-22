# gmail_sorter — tri de la boîte Gmail dédiée aux concours

Ce module lit la boîte Gmail réservée aux jeux concours, classe chaque mail, applique des
libellés `Concours/*`, signale les arnaques et met à jour le statut des concours dans la base
SQLite de l'application.

## Ce qu'il fait (et ne fait jamais)

| Il fait | Il ne fait jamais |
|---|---|
| Lire les en-têtes et le corps texte des mails de la boîte de réception | Supprimer, mettre à la corbeille ou archiver un mail |
| Créer les libellés `Concours/*` s'ils manquent et les **ajouter** aux mails | Envoyer ou répondre à un mail |
| Écrire le résultat dans les tables `emails` et `contests` | Cliquer sur un lien ou ouvrir une URL d'un mail |
| Signaler les mails suspects et leurs motifs | Retirer un libellé ou déplacer un mail |

Portée OAuth demandée : `https://www.googleapis.com/auth/gmail.modify` (lecture + libellés), la plus
étroite qui permette de poser des libellés. Le code n'appelle que quatre opérations de l'API
(lister, lire, créer un libellé, ajouter un libellé) ; un test automatique vérifie l'absence
d'appel de suppression ou d'envoi.

## Libellés

| Libellé | Contenu |
|---|---|
| `Concours/Confirmation` | participation enregistrée / à confirmer |
| `Concours/Gagnant` | annonce de gain **non suspecte** |
| `Concours/Newsletter` | lettres d'information (en-tête `List-Unsubscribe`, lien de désinscription) |
| `Concours/Organisateur` | échanges avec un organisateur (règlement, dotation, résultat négatif…) |
| `Concours/Indésirable` | spam et mails suspects qui ne sont pas des annonces de gain |
| `Concours/Suspect` | tout mail présentant des signes d'arnaque (se cumule avec le précédent) |

Un faux mail « gagnant » reçoit **uniquement** `Concours/Suspect` (jamais `Concours/Gagnant`) pour ne
pas être confondu avec un vrai gain. Les mails de catégorie `autre` ne reçoivent aucun libellé mais
sont enregistrés en base. Les mails restent dans la boîte de réception.

## Règles de classification (`rules.py`)

Ordre de décision : gain annoncé (sauf formule négative « nous sommes au regret… »), puis
confirmation de participation, puis newsletter, puis organisateur, puis spam, sinon `autre`.

Signaux de suspicion (poids 2 = fort, 1 = indice), tous listés en français dans
`emails.suspicious_reasons` :

- demande de paiement ou de frais (frais de port, de dossier, taxes, virement, mandat cash…) : **2**
- demande de RIB/IBAN, carte bancaire, cryptogramme, mot de passe : **2**
- nom affiché qui annonce un autre domaine que le vrai domaine d'envoi ; lien vers une adresse IP ou un domaine à caractères trompeurs : **2**
- formules de loterie type « votre adresse e-mail a été sélectionnée » : **2**
- liens raccourcis (bit.ly, tinyurl…), liens vers un domaine différent de celui de l'expéditeur, extension suspecte (`.top`, `.xyz`…), adresse de réponse différente, expéditeur sur messagerie grand public se faisant passer pour officiel, échec SPF/DKIM/DMARC, ton d'urgence, « Cher client », demande de pièce d'identité : **1**

Les formules rassurantes (« livraison gratuite », « aucun frais », « aucune carte bancaire ») sont
neutralisées avant analyse.

Seuils : un mail **gagnant** est suspect dès 1 point (un vrai gain doit être irréprochable) ; une
**newsletter** à partir de 3 points (les newsletters légitimes multiplient les liens de suivi) ;
les autres à partir de 2 points. Un mail suspect qui n'est pas « gagnant » est reclassé
`indesirable`. Les règles sont volontairement simples et lisibles : elles produisent des faux
positifs plutôt que des faux négatifs ; un mail signalé à tort se corrige à la main dans Gmail.

## Rattachement à un concours et statuts

Le mail est rattaché à un concours si le nom de l'organisateur (sans « SAS », « France »…) ou le
titre du concours apparaît dans l'expéditeur (nom ou domaine), l'objet ou le début du corps. En cas
d'égalité entre plusieurs concours, seuls ceux déjà `played`/`waiting` sont retenus ; s'il en reste
plusieurs, **rien n'est rattaché** (mieux vaut ne pas marquer le mauvais concours « gagné »).

- confirmation non suspecte : `new`/`todo`/`played` -> `waiting` ;
- gagnant **et** non suspect : -> `won` ;
- gagnant suspect : statut inchangé, mail lié au concours et note ajoutée aux notes du concours ;
- un concours `won`, `lost` ou `ignored` n'est jamais rétrogradé par une confirmation.

Le traitement est **idempotent** : un mail déjà présent dans `emails.gmail_id` n'est jamais relu.

## Configuration pas à pas (Google Cloud)

> Les intitulés de la console Google changent de temps en temps (« Écran de consentement OAuth »
> devient « Google Auth Platform » dans les versions récentes) ; la logique reste la même.
> Utilisez de préférence une boîte Gmail **dédiée** aux concours.

1. **Créer un projet** : ouvrez <https://console.cloud.google.com/>, menu du sélecteur de projet
   > *Nouveau projet* > nom `concours-tracker` > *Créer*.
2. **Activer l'API Gmail** : *API et services* > *Bibliothèque* > « Gmail API » > *Activer*.
3. **Écran de consentement OAuth** : *API et services* > *Écran de consentement OAuth*
   (ou *Google Auth Platform*) :
   - type d'utilisateur : **Externe** ;
   - nom de l'application (`Concours Tracker`), adresse e-mail d'assistance et de contact : la vôtre ;
   - *Portées* (Accès aux données) : ajoutez `.../auth/gmail.modify` ;
   - état de publication : **Test** ;
   - *Utilisateurs test* : ajoutez **l'adresse Gmail de la boîte dédiée** (sans cela Google refuse la connexion).
4. **Créer le client OAuth** : *Identifiants* > *Créer des identifiants* > *ID client OAuth* >
   type d'application **Application de bureau** > *Créer* > *Télécharger au format JSON*.
   Renommez le fichier en `credentials.json` et placez-le dans `data/gmail/` (ou à côté du script).
5. **Autoriser l'accès, sur le PC** (pas sur le NAS : il faut un navigateur) :
   ```bash
   pip install google-api-python-client google-auth-oauthlib google-auth-httplib2
   # depuis la racine du projet
   python -m gmail_sorter.auth_setup --data-dir ./data
   ```
   Le navigateur s'ouvre : connectez-vous avec la boîte dédiée. Google affiche « Google n'a pas
   validé cette application » : *Paramètres avancés* > *Accéder à Concours Tracker (non sécurisé)*
   (c'est votre propre application), puis acceptez la portée demandée. Le script écrit
   `data/gmail/token.json`, affiche l'adresse autorisée et crée les libellés `Concours/*`.
   Sans navigateur sur la machine : ajoutez `--no-browser` et ouvrez l'adresse affichée ailleurs.
6. **Copier le jeton vers le NAS** : copiez `token.json` dans le volume monté sur `/data`, c'est-à-dire
   `<dossier du compose>/data/gmail/token.json` (soit `/data/gmail/token.json` dans le conteneur).
   Fichier secret : ne le partagez pas, ne le versionnez pas. `credentials.json` n'a pas besoin
   d'aller sur le NAS (le jeton contient déjà ce qu'il faut pour se rafraîchir).
7. **Vérifier** : lancez un essai à blanc (voir plus bas) ou attendez la prochaine exécution
   planifiée (toutes les 2 h) puis consultez la page Journal.

## Attention : le jeton expire après 7 jours en mode Test

Tant que l'écran de consentement est en état **Test**, Google invalide le jeton de rafraîchissement
au bout de **7 jours**. Le tri s'arrête alors avec l'erreur `invalid_grant` / « Jeton Gmail refusé ou
expiré ». Pour l'éviter, passez l'application en **production** pour usage personnel :

1. *Écran de consentement OAuth* (ou *Google Auth Platform* > *Audience*) > **Publier l'application**
   > confirmer. L'état devient « En production ».
2. Vous n'avez **pas** besoin de faire vérifier l'application par Google pour un usage personnel :
   elle reste « non validée » (écran d'avertissement à la connexion, limite de 100 utilisateurs),
   ce qui est sans importance pour une seule boîte.
3. **Refaites l'étape 5** (`auth_setup.py`) et recopiez le nouveau `token.json` : un jeton émis
   pendant la phase Test garde sa limite de 7 jours.

Le jeton peut malgré tout être révoqué (changement du mot de passe Google, retrait de l'accès dans
*Compte Google > Sécurité > Applications tierces*, ou 6 mois d'inactivité) : dans ce cas, refaites
simplement les étapes 5 et 6.

## Utilisation manuelle

```bash
# essai à blanc : classe sans poser de libellé ni écrire en base
python -m gmail_sorter --db ./data/concours.db --data-dir ./data --dry-run
# vrai passage
python -m gmail_sorter --db ./data/concours.db --data-dir ./data
```

`--dry-run` n'applique aucun libellé, ne crée aucun libellé **et n'écrit rien en base** (sinon les
mails seraient marqués « traités » et ne recevraient jamais leur libellé au vrai passage).

Depuis le code : `gmail_sorter.sorter.run_sort(db_path, data_dir, max_messages=200, dry_run=False)`
retourne `{"processed", "by_category", "suspicious", "linked", "status_updates", "errors", "dry_run"}`.
Elle lève `GmailNotConfigured` si `token.json` est absent (tâche à ignorer proprement) et
`GmailAuthError` si le jeton est expiré ou révoqué (`gmail_client.is_configured(data_dir)` permet de
tester la présence du jeton avant d'appeler).

## Organisation du code

| Fichier | Rôle |
|---|---|
| `gmail_client.py` | fine enveloppe de l'API Gmail (lister, lire, libellés), jeton, décodage des messages |
| `rules.py` | classification et détection d'arnaques : fonctions pures, sans réseau |
| `sorter.py` | orchestration, rattachement au concours, écriture SQLite, statuts |
| `auth_setup.py` | script d'autorisation OAuth à lancer sur le PC |
| `models.py` | dataclass `MailMessage` |

## Tests

```bash
pytest tests/test_gmail_rules.py tests/test_gmail_sorter.py tests/test_gmail_client.py
```

Les tests n'utilisent ni réseau ni compte Gmail : faux client, faux service API et base SQLite
temporaire. Pour ajouter un cas, ajoutez un mail d'exemple dans `tests/test_gmail_rules.py`.
