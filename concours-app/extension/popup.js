/*
 * popup.js — interface du popup : état de connexion, concours de l'onglet, actions.
 * Les données du serveur sont affichées via textContent (jamais innerHTML).
 */
(function () {
  'use strict';
  const { ApiError, describeError } = ConcoursApi;
  const $ = (id) => document.getElementById(id);

  const STATUTS = {
    new: 'Nouveau', todo: 'À jouer', played: 'Joué', waiting: 'En attente',
    won: 'Gagné', lost: 'Perdu', ignored: 'Ignoré',
  };
  const CLES = {
    civilite: 'Civilité', prenom: 'Prénom', nom: 'Nom', nom_complet: 'Nom complet', email: 'E-mail',
    telephone: 'Téléphone', adresse: 'Adresse', complement: "Complément d'adresse", code_postal: 'Code postal',
    ville: 'Ville', pays: 'Pays', date_naissance: 'Date de naissance', date_naissance_jour: 'Jour de naissance',
    date_naissance_mois: 'Mois de naissance', date_naissance_annee: 'Année de naissance',
  };

  let state = { client: null, settings: null, tab: null, contest: null };

  /* ---------- helpers d'affichage ---------- */

  function fmtDate(iso) {
    if (!iso) return '—';
    const d = new Date(iso);
    if (isNaN(d)) return String(iso);
    const dateOnly = /^\d{4}-\d{2}-\d{2}$/.test(String(iso));
    return d.toLocaleDateString('fr-FR', { day: '2-digit', month: '2-digit', year: 'numeric' })
      + (dateOnly ? '' : ' ' + d.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' }));
  }

  function setConn(kind, text) {
    const c = $('conn');
    c.className = 'pill' + (kind ? ' ' + kind : '');
    c.textContent = text;
  }

  function showMessage(text, kind) {
    const m = $('message');
    m.hidden = !text;
    m.className = 'msg ' + (kind || '');
    m.textContent = text || '';
  }

  /** Affiche une erreur API avec les actions de récupération adaptées. */
  async function showError(err) {
    showMessage(describeError(err), 'err');
    if (err instanceof ApiError) {
      if (err.code === 'unauthorized') { setConn('err', 'Clé invalide'); $('btn-options').hidden = false; }
      else if (err.code === 'not_configured' || err.code === 'invalid_url') { setConn('err', 'Non configuré'); $('btn-options').hidden = false; }
      else {
        setConn('err', err.code === 'timeout' ? 'Pas de réponse' : 'Hors ligne');
        $('btn-options').hidden = false;
        if (state.settings && state.settings.serverUrl && !(await ConcoursCommon.hasServerPermission(state.settings.serverUrl))) {
          $('btn-perm').hidden = false; // l'accès au serveur n'a peut-être jamais été accordé
        }
      }
    } else {
      setConn('err', 'Erreur');
    }
  }

  function renderContest(c) {
    state.contest = c;
    $('contest').hidden = !c;
    $('no-contest').hidden = !!c;
    $('btn-played').disabled = !c;
    $('btn-ignore').disabled = !c || c.status === 'ignored';
    if (!c) return;
    $('c-title').textContent = c.title || '(sans titre)';
    $('c-org').textContent = c.organizer || '—';
    $('c-prize').textContent = c.prize || '—';
    $('c-status').textContent = STATUTS[c.status] || c.status || '—';
    $('c-ends').textContent = fmtDate(c.ends_at);
    $('c-next').textContent = fmtDate(c.next_play_at);
    $('answer-box').hidden = !c.answer;
    $('c-answer').textContent = c.answer || '';
  }

  function renderSummary(s) {
    const box = $('summary');
    box.replaceChildren();
    box.hidden = false;
    const add = (tag, text, cls) => {
      const n = document.createElement(tag);
      n.textContent = text;
      if (cls) n.className = cls;
      box.appendChild(n);
      return n;
    };
    add('strong', s.filled.length
      ? `${s.filled.length} champ${s.filled.length > 1 ? 's' : ''} prérempli${s.filled.length > 1 ? 's' : ''}`
      : (s.controls ? 'Aucun champ prérempli' : 'Aucun formulaire détecté sur cette page'));
    if (s.filled.length) {
      const ul = document.createElement('ul');
      s.filled.forEach((f) => {
        const li = document.createElement('li');
        li.textContent = CLES[f.key] || f.key;
        ul.appendChild(li);
      });
      box.appendChild(ul);
    }
    if (s.alreadyFilled) add('p', `${s.alreadyFilled} champ(s) déjà renseigné(s), laissé(s) tel(s) quel(s).`, 'muted');
    if (s.unknown) add('p', `${s.unknown} champ(s) non reconnu(s), entourés en orange : à remplir vous-même.`);
    if (s.consent.length) {
      add('p', `${s.consent.length} case(s) de consentement / conditions / newsletter, entourées en rouge : NON cochées, à vous de décider.`).style.fontWeight = '600';
    }
    if (s.civiliteNotChecked) add('p', 'Civilité : options non reconnues, à cocher vous-même.');
    if (s.missing.length) {
      add('p', 'Profil incomplet pour : ' + s.missing.map((k) => CLES[k] || k).join(', ') + '.', 'muted');
    }
    if (s.captcha) add('p', 'CAPTCHA détecté : à résoudre vous-même.').style.fontWeight = '600';
    add('p', "Relisez tout, puis cliquez vous-même sur « Valider » : l'extension n'envoie jamais le formulaire.", 'muted');
  }

  /* ---------- onglet cible ---------- */

  /** Onglet actif ; `?tab=<id>` permet de cibler un onglet précis (tests / débogage). */
  async function getTargetTab() {
    const forced = new URLSearchParams(location.search).get('tab');
    if (forced) return chrome.tabs.get(Number(forced));
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    return tab || null;
  }

  function isWebUrl(u) { return /^https?:\/\//i.test(u || ''); }

  /* ---------- actions ---------- */

  async function onPrefill() {
    if (!state.tab) return;
    showMessage('', '');
    $('btn-prefill').disabled = true;
    $('btn-prefill').textContent = 'Préremplissage…';
    try {
      const r = await chrome.runtime.sendMessage({ type: 'prefill', tabId: state.tab.id });
      if (!r) showMessage("Pas de réponse de l'extension (service worker).", 'err');
      else if (!r.ok) {
        showMessage(r.error.message, 'err');
        if (r.error.code === 'unauthorized') { setConn('err', 'Clé invalide'); $('btn-options').hidden = false; }
        if (r.error.code === 'unreachable' || r.error.code === 'timeout') setConn('err', 'Hors ligne');
      } else renderSummary(r.summary);
    } catch (e) {
      showMessage(describeError(e), 'err');
    } finally {
      $('btn-prefill').disabled = false;
      $('btn-prefill').textContent = 'Préremplir le formulaire';
    }
  }

  async function onPlayed() {
    if (!state.contest) return;
    $('btn-played').disabled = true;
    try {
      const r = await state.client.markPlayed(state.contest.id);
      const upd = r && (r.contest || r);
      if (upd && upd.id === state.contest.id) renderContest(Object.assign({}, state.contest, upd));
      else renderContest(Object.assign({}, state.contest, { status: 'played' }));
      showMessage('Participation enregistrée.', 'ok');
    } catch (e) {
      await showError(e);
    } finally {
      $('btn-played').disabled = !state.contest;
    }
  }

  async function onIgnore() {
    if (!state.contest) return;
    if (!confirm('Ignorer ce concours ? Il ne sera plus proposé à jouer.')) return;
    $('btn-ignore').disabled = true;
    try {
      const r = await state.client.patchContest(state.contest.id, { status: 'ignored' });
      renderContest(Object.assign({}, state.contest, r && r.id === state.contest.id ? r : { status: 'ignored' }));
      showMessage('Concours ignoré.', 'ok');
    } catch (e) {
      $('btn-ignore').disabled = false;
      await showError(e);
    }
  }

  async function onCopy() {
    try {
      await navigator.clipboard.writeText(state.contest.answer);
      $('btn-copy').textContent = 'Copié';
      setTimeout(() => { $('btn-copy').textContent = 'Copier'; }, 1500);
    } catch (e) {
      showMessage('Copie impossible : sélectionnez la réponse manuellement.', 'warn');
    }
  }

  async function onPermission() {
    const ok = await ConcoursCommon.requestServerPermission(state.settings.serverUrl);
    if (ok) { $('btn-perm').hidden = true; showMessage('', ''); init(); }
    else showMessage("Accès au serveur refusé : l'extension ne pourra pas le joindre.", 'warn');
  }

  /* ---------- initialisation ---------- */

  async function init() {
    showMessage('', '');
    $('btn-perm').hidden = true;
    $('btn-options').hidden = true;
    setConn('', 'Connexion…');

    const { settings, client } = await ConcoursCommon.getClient();
    state.settings = settings; state.client = client;
    state.tab = await getTargetTab();
    const url = state.tab && state.tab.url;
    $('tab-host').textContent = isWebUrl(url) ? new URL(url).host + new URL(url).pathname : 'Page non web (aucun préremplissage possible).';
    $('btn-prefill').disabled = !(state.tab && isWebUrl(url));

    if (!settings.serverUrl || !settings.apiKey) {
      renderContest(null); $('no-contest').hidden = true;
      setConn('err', 'Non configuré');
      showMessage("Renseignez l'adresse du serveur et la clé API dans les options.", 'warn');
      $('btn-options').hidden = false;
      return;
    }
    $('open-dashboard').href = settings.serverUrl;
    $('open-dashboard').hidden = false;

    try {
      if (isWebUrl(url)) {
        renderContest(await client.lookup(url));
      } else {
        renderContest(null); $('no-contest').hidden = true;
        await client.health();
      }
      setConn('ok', 'Connecté');
    } catch (e) {
      renderContest(null); $('no-contest').hidden = true;
      await showError(e);
    }
  }

  $('btn-prefill').addEventListener('click', onPrefill);
  $('btn-played').addEventListener('click', onPlayed);
  $('btn-ignore').addEventListener('click', onIgnore);
  $('btn-copy').addEventListener('click', onCopy);
  $('btn-perm').addEventListener('click', onPermission);
  $('btn-options').addEventListener('click', () => chrome.runtime.openOptionsPage());
  $('open-options').addEventListener('click', (e) => { e.preventDefault(); chrome.runtime.openOptionsPage(); });
  init();
})();
