/*
 * options.js — saisie de l'URL du serveur et de la clé API, test de connexion.
 * La permission d'accès à l'origine du serveur est demandée au clic (optional_host_permissions).
 */
(function () {
  'use strict';
  const { ApiError, describeError, normalizeServerUrl } = ConcoursApi;
  const $ = (id) => document.getElementById(id);

  function show(text, kind) {
    const r = $('result');
    r.hidden = !text;
    r.className = 'msg ' + (kind || '');
    r.replaceChildren();
    (Array.isArray(text) ? text : [text]).forEach((t) => {
      const p = document.createElement('div');
      p.textContent = t;
      r.appendChild(p);
    });
  }

  /** Lit et valide le formulaire ; retourne {serverUrl, apiKey} ou null (message affiché). */
  function readForm() {
    try {
      const { url } = normalizeServerUrl($('serverUrl').value);
      const apiKey = $('apiKey').value.trim();
      if (!apiKey) { show('Saisissez la clé API.', 'warn'); return null; }
      return { serverUrl: url, apiKey };
    } catch (e) {
      show(describeError(e), 'warn');
      return null;
    }
  }

  /** Demande la permission hôte si besoin (doit se faire dans le geste utilisateur). */
  async function ensurePermission(serverUrl) {
    if (await ConcoursCommon.hasServerPermission(serverUrl)) return true;
    try {
      return await ConcoursCommon.requestServerPermission(serverUrl);
    } catch (e) {
      return false;
    }
  }

  async function testConnection(cfg) {
    const client = ConcoursApi.createClient({ baseUrl: cfg.serverUrl, apiKey: cfg.apiKey });
    const lines = [];
    try {
      const h = await client.health();
      lines.push('Serveur joignable' + (h && h.version ? ` (version ${h.version})` : '') + '.');
      const p = await client.getProfile();
      lines.push('Clé API valide.');
      const n = p ? Object.values(p).filter((v) => String(v || '').trim() !== '').length : 0;
      lines.push(n ? `Profil trouvé : ${n} champ(s) renseigné(s).`
        : "Le profil est vide : complétez-le dans l'interface web (page Profil) pour pouvoir préremplir.");
      show(lines, n ? 'ok' : 'warn');
    } catch (e) {
      show(describeError(e), 'err');
      if (e instanceof ApiError && (e.code === 'unreachable' || e.code === 'timeout')
        && !(await ConcoursCommon.hasServerPermission(cfg.serverUrl))) {
        show([describeError(e), "L'accès de l'extension à ce serveur n'a pas été autorisé : cliquez à nouveau sur « Tester la connexion » et acceptez la demande."], 'err');
      }
    }
  }

  async function load() {
    const s = await ConcoursCommon.getSettings();
    $('serverUrl').value = s.serverUrl;
    $('apiKey').value = s.apiKey;
  }

  $('toggle-key').addEventListener('click', () => {
    const input = $('apiKey');
    const reveal = input.type === 'password';
    input.type = reveal ? 'text' : 'password';
    $('toggle-key').textContent = reveal ? 'Masquer' : 'Afficher';
    $('toggle-key').setAttribute('aria-pressed', String(reveal));
  });

  $('form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const cfg = readForm();
    if (!cfg) return;
    const granted = await ensurePermission(cfg.serverUrl); // d'abord : le geste utilisateur est encore valide
    await ConcoursCommon.saveSettings(cfg);
    $('serverUrl').value = cfg.serverUrl;
    if (!granted) {
      show(['Réglages enregistrés, mais accès au serveur non autorisé.',
        "Sans cette autorisation l'extension peut échouer à joindre le serveur : réessayez et acceptez la demande."], 'warn');
      return;
    }
    show('Réglages enregistrés.', 'ok');
    await testConnection(cfg);
  });

  $('btn-test').addEventListener('click', async () => {
    const cfg = readForm();
    if (!cfg) return;
    show('Test en cours…', '');
    await ensurePermission(cfg.serverUrl);
    await testConnection(cfg);
  });

  load();
})();
