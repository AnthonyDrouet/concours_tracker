/*
 * background.js — service worker (Manifest V3).
 *
 * Rôles :
 *   1. À l'installation, ouvrir la page d'options pour configurer le serveur.
 *   2. Orchestrer le préremplissage demandé par le popup : récupérer le profil, injecter
 *      fieldmatch.js + content.js dans l'onglet (activeTab) puis lancer le remplissage.
 *
 * Aucune surveillance de la navigation : l'extension ne lit une page que sur clic de l'utilisateur.
 */
importScripts('api.js', 'common.js');

chrome.runtime.onInstalled.addListener(async (details) => {
  if (details.reason !== 'install') return;
  const s = await ConcoursCommon.getSettings();
  if (!s.serverUrl || !s.apiKey) chrome.runtime.openOptionsPage();
});

/** Fusionne les résultats de plusieurs frames en un seul résumé. */
function mergeFrameResults(results) {
  const out = {
    filled: [], alreadyFilled: 0, unknown: 0, consent: [], missing: [],
    civiliteNotChecked: false, captcha: false, controls: 0, frames: 0,
  };
  const miss = new Set();
  for (const r of results) {
    if (!r || !r.result) continue;
    const x = r.result;
    out.frames++;
    out.filled.push(...x.filled);
    out.alreadyFilled += x.alreadyFilled;
    out.unknown += x.unknown;
    out.consent.push(...x.consent);
    x.missing.forEach((k) => miss.add(k));
    out.civiliteNotChecked = out.civiliteNotChecked || x.civiliteNotChecked;
    out.captcha = out.captcha || x.captcha;
    out.controls += x.controls;
  }
  out.missing = Array.from(miss);
  return out;
}

async function prefill(tabId) {
  const { client } = await ConcoursCommon.getClient();
  const profile = await client.getProfile(); // peut lever ApiError (injoignable, clé invalide…)
  const target = { tabId, allFrames: true };
  try {
    await chrome.scripting.executeScript({ target, files: ['fieldmatch.js', 'content.js'] });
    const results = await chrome.scripting.executeScript({
      target,
      func: (p) => (typeof window.__concoursPrefill === 'function' ? window.__concoursPrefill(p) : null),
      args: [profile],
    });
    return { ok: true, summary: mergeFrameResults(results) };
  } catch (e) {
    return {
      ok: false,
      error: {
        code: 'injection',
        message: "Impossible de lire cette page (page protégée du navigateur, ou accès non accordé). "
          + "Cliquez sur l'icône de l'extension depuis l'onglet du concours. Détail : " + (e && e.message ? e.message : e),
      },
    };
  }
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (!msg || msg.type !== 'prefill') return false;
  prefill(msg.tabId)
    .then(sendResponse)
    .catch((e) => sendResponse({
      ok: false,
      error: { code: e && e.code ? e.code : 'unknown', message: ConcoursApi.describeError(e) },
    }));
  return true; // réponse asynchrone
});
