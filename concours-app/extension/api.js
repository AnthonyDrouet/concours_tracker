/*
 * api.js — client HTTP du serveur Concours Tracker (utilisé par le popup, les options
 * et le service worker). Logique pure : `fetch` est injectable pour les tests node.
 *
 * Toutes les erreurs sont des `ApiError` avec un `code` stable et un message en français :
 *   not_configured | invalid_url | unreachable | timeout | unauthorized | not_found | http | invalid_response
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.ConcoursApi = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  class ApiError extends Error {
    constructor(code, message, status) {
      super(message);
      this.name = 'ApiError';
      this.code = code;
      this.status = status || null;
    }
  }

  /**
   * Normalise l'URL saisie : ajoute http:// si absent, retire le slash final,
   * refuse tout schéma autre que http(s). Retourne {url, origin} ou lève ApiError('invalid_url').
   */
  function normalizeServerUrl(input) {
    let s = String(input || '').trim();
    if (!s) throw new ApiError('invalid_url', "L'adresse du serveur est vide.");
    if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(s)) s = 'http://' + s;
    let u;
    try { u = new URL(s); } catch (e) { throw new ApiError('invalid_url', "Adresse du serveur invalide."); }
    if (u.protocol !== 'http:' && u.protocol !== 'https:') {
      throw new ApiError('invalid_url', "Seules les adresses http:// et https:// sont acceptées.");
    }
    const path = u.pathname.replace(/\/+$/, '');
    return { url: u.origin + path, origin: u.origin };
  }

  /** Motif de permission hôte pour l'origine du serveur (ex. « http://192.168.1.20:8080/* »). */
  function originPattern(url) {
    return normalizeServerUrl(url).origin + '/*';
  }

  /** Texte lisible d'une erreur, pour affichage direct. */
  function describeError(err) {
    if (err instanceof ApiError) return err.message;
    return 'Erreur inattendue : ' + (err && err.message ? err.message : String(err));
  }

  /**
   * @param {{baseUrl:string, apiKey:string, fetchImpl?:Function, timeoutMs?:number}} cfg
   */
  function createClient(cfg) {
    const baseUrl = cfg && cfg.baseUrl ? String(cfg.baseUrl).replace(/\/+$/, '') : '';
    const apiKey = cfg && cfg.apiKey ? String(cfg.apiKey) : '';
    const timeoutMs = (cfg && cfg.timeoutMs) || 8000;
    const fetchImpl = (cfg && cfg.fetchImpl) || (typeof fetch !== 'undefined' ? fetch.bind(globalThis) : null);

    async function request(method, path, body, opts) {
      if (!baseUrl || !apiKey) {
        throw new ApiError('not_configured', "L'extension n'est pas configurée : renseignez l'adresse du serveur et la clé API dans les options.");
      }
      const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
      const timer = ctrl ? setTimeout(() => ctrl.abort(), timeoutMs) : null;
      let resp;
      try {
        resp = await fetchImpl(baseUrl + path, {
          method,
          headers: Object.assign({ 'X-API-Key': apiKey, 'Accept': 'application/json' },
            body !== undefined ? { 'Content-Type': 'application/json' } : {}),
          body: body !== undefined ? JSON.stringify(body) : undefined,
          signal: ctrl ? ctrl.signal : undefined,
          cache: 'no-store',
          credentials: 'omit',
        });
      } catch (e) {
        if (e && e.name === 'AbortError') {
          throw new ApiError('timeout', `Le serveur ne répond pas (délai de ${Math.round(timeoutMs / 1000)} s dépassé).`);
        }
        throw new ApiError('unreachable', "Serveur injoignable : vérifiez l'adresse, que le NAS est allumé et que vous êtes sur le réseau local (ou le VPN).");
      } finally {
        if (timer) clearTimeout(timer);
      }

      if (resp.status === 401 || resp.status === 403) {
        throw new ApiError('unauthorized', 'Clé API refusée par le serveur : vérifiez la clé dans les options.', resp.status);
      }
      if (resp.status === 404) {
        if (opts && opts.notFoundNull) return null;
        throw new ApiError('not_found', 'Ressource introuvable sur le serveur.', 404);
      }
      if (!resp.ok) {
        throw new ApiError('http', `Le serveur a répondu avec une erreur (HTTP ${resp.status}).`, resp.status);
      }
      if (resp.status === 204) return {};
      try {
        return await resp.json();
      } catch (e) {
        throw new ApiError('invalid_response', "Réponse inattendue du serveur (ce n'est pas du JSON) : l'adresse pointe-t-elle bien vers Concours Tracker ?", resp.status);
      }
    }

    return {
      health: () => request('GET', '/api/health'),
      getProfile: () => request('GET', '/api/profile'),
      /** Retourne le concours ou null si aucun ne correspond (404). */
      lookup: (pageUrl) => request('GET', '/api/contests/lookup?url=' + encodeURIComponent(pageUrl), undefined, { notFoundNull: true }),
      markPlayed: (id) => request('POST', `/api/contests/${encodeURIComponent(id)}/played`, {}),
      patchContest: (id, data) => request('PATCH', `/api/contests/${encodeURIComponent(id)}`, data),
    };
  }

  return { ApiError, normalizeServerUrl, originPattern, describeError, createClient };
});
