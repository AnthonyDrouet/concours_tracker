/*
 * common.js — accès aux réglages (chrome.storage.local) et aux permissions hôte.
 * Utilisable dans le popup, la page d'options et le service worker (aucun accès au DOM).
 * Dépend de api.js (chargé avant).
 */
(function (root) {
  'use strict';
  const KEY = 'concoursSettings';

  /** Lit {serverUrl, apiKey} ; valeurs vides si rien n'est enregistré. */
  async function getSettings() {
    const data = await chrome.storage.local.get(KEY);
    const s = data[KEY] || {};
    return { serverUrl: s.serverUrl || '', apiKey: s.apiKey || '' };
  }

  async function saveSettings(settings) {
    await chrome.storage.local.set({ [KEY]: { serverUrl: settings.serverUrl, apiKey: settings.apiKey } });
  }

  async function getClient(overrides) {
    const s = Object.assign(await getSettings(), overrides || {});
    return { settings: s, client: root.ConcoursApi.createClient({ baseUrl: s.serverUrl, apiKey: s.apiKey }) };
  }

  /** L'extension a-t-elle déjà accès à l'origine du serveur ? */
  async function hasServerPermission(serverUrl) {
    try {
      return await chrome.permissions.contains({ origins: [root.ConcoursApi.originPattern(serverUrl)] });
    } catch (e) {
      return false;
    }
  }

  /** Demande la permission hôte pour le serveur. DOIT être appelé depuis un geste utilisateur (clic). */
  async function requestServerPermission(serverUrl) {
    return chrome.permissions.request({ origins: [root.ConcoursApi.originPattern(serverUrl)] });
  }

  root.ConcoursCommon = { getSettings, saveSettings, getClient, hasServerPermission, requestServerPermission };
})(typeof self !== 'undefined' ? self : this);
