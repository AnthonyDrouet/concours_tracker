# Extension Chrome « Concours Tracker »

Extension Manifest V3 (JavaScript pur, sans build) qui préremplit les formulaires de jeux concours
avec le profil enregistré sur votre serveur Concours Tracker.

**Ce qu'elle ne fait jamais** : soumettre un formulaire, cocher une case de consentement / CGU / newsletter
(elles sont seulement entourées en rouge), contourner un CAPTCHA (simple signalement).

## Installation (mode développeur)

1. Chrome : `chrome://extensions` puis activer **Mode développeur**.
2. **Charger l'extension non empaquetée** et choisir ce dossier `extension/`.
3. La page d'options s'ouvre : saisir l'adresse du serveur (ex. `http://192.168.1.20:8080`) et la clé API
   (`API_KEY` du fichier `.env`), cliquer sur **Enregistrer** puis accepter la demande d'accès à ce serveur.
4. **Tester la connexion** vérifie le serveur, la clé et la présence d'un profil.

## Utilisation

Sur la page d'un concours, cliquer sur l'icône de l'extension :

- l'état de connexion et le concours correspondant à l'onglet (via `/api/contests/lookup`) s'affichent, avec la réponse connue (bouton Copier) ;
- **Préremplir le formulaire** : champs remplis en vert, champs non reconnus en orange pointillé, cases de consentement en rouge (non cochées) ;
- relisez, résolvez le CAPTCHA éventuel, puis cliquez vous-même sur « Valider » ;
- **Marquer joué** (`POST /played`) et **Ignorer** (`PATCH` statut `ignored`).

Les champs déjà remplis ne sont jamais écrasés. Les formulaires dans des iframes sont gérés lorsque Chrome accorde l'accès à la frame
(sinon, ouvrez l'iframe dans son propre onglet).

## Permissions

`activeTab` + `scripting` (injection uniquement au clic), `storage` (URL + clé dans `chrome.storage.local`),
`optional_host_permissions` (demandée à l'enregistrement, pour la seule origine du serveur). Aucune permission `<all_urls>` permanente.
Aucune surveillance de la navigation : l'URL de l'onglet n'est envoyée à votre serveur que lorsque vous ouvrez le popup.

## Fichiers

| Fichier | Rôle |
|---|---|
| `manifest.json` | Déclaration MV3 |
| `fieldmatch.js` | Détection de champs FR/EN (pure, testée avec node) |
| `content.js` | Script injecté à la demande : remplissage, surlignage |
| `api.js` / `common.js` | Client HTTP (erreurs en français) / réglages et permissions |
| `background.js` | Service worker : profil + injection |
| `popup.*`, `options.*`, `theme.css` | Interfaces |
| `tools/make_icons.py` | Génère `icons/*.png` (`python3 tools/make_icons.py`) |

## Tests

```bash
node --test extension/tests/*.test.js          # unitaires (détection de champs, client API), sans réseau
xvfb-run -a node extension/tests/e2e/run.js    # bout en bout dans Chromium (Playwright), serveur factice local
```

Le test e2e charge l'extension dans Chromium non headless et vérifie le préremplissage d'une page de test, la non-coche des
consentements, l'absence de soumission, et les cas serveur injoignable / clé invalide / aucun concours. Il ajoute à une
copie du manifeste des `host_permissions` sur 127.0.0.1, car `activeTab` ne peut pas être accordé par automatisation.

## Dictionnaire de détection

Civilité, prénom, nom, nom complet, e-mail, téléphone, adresse, complément, code postal, ville, pays, date de naissance
(champ unique, ou jour/mois/année en listes), d'après `autocomplete`, `type`, `name`, `id`, `label`, `aria-label`,
`placeholder`, `title`. Pour ajouter des synonymes : tableau `RULES` de `fieldmatch.js`, puis ajouter un test.
