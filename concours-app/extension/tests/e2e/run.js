/*
 * Test de bout en bout dans un vrai Chromium (extension chargée, mode non headless sous Xvfb) :
 *   xvfb-run -a node extension/tests/e2e/run.js
 *
 * Un serveur factice implémente l'API (X-API-Key, /api/profile, lookup, played, PATCH) et sert la page de test.
 * Limite : activeTab ne peut pas être accordé par automatisation ; on ajoute donc au manifeste de la COPIE de
 * test des host_permissions sur 127.0.0.1. Le reste du code est celui de l'extension, sans modification.
 */
const http = require('http');
const fs = require('fs');
const os = require('os');
const path = require('path');
const assert = require('assert/strict');
const { chromium } = require('playwright');

const EXT_SRC = path.resolve(__dirname, '..', '..');
const API_KEY = 'cle-de-test';
const PROFILE = {
  civilite: 'Mme', prenom: 'Claire', nom: 'Martin', email: 'claire.martin@example.test', telephone: '0612345678',
  adresse: '12 rue des Lilas', complement: '', code_postal: '27460', ville: 'Igoville', pays: 'France', date_naissance: '1985-03-07',
};
const CONTEST = { id: 42, title: 'Gagnez un séjour', organizer: 'Voyages Test', prize: 'Un week-end', status: 'todo', ends_at: '2026-12-31', answer: 'Réponse 42', next_play_at: null };

const calls = [];
let apiMode = 'ok'; // ok | nocontest

function startServer() {
  return new Promise((resolve) => {
    const srv = http.createServer((req, res) => {
      const u = new URL(req.url, 'http://x');
      if (u.pathname.startsWith('/concours-test/')) {
        res.setHeader('Content-Type', 'text/html; charset=utf-8');
        return res.end(fs.readFileSync(path.join(__dirname, 'form.html')));
      }
      calls.push(`${req.method} ${u.pathname}`);
      const send = (code, obj) => { res.writeHead(code, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(obj)); };
      if (req.headers['x-api-key'] !== API_KEY) return send(401, { detail: 'bad key' });
      let body = '';
      req.on('data', (c) => (body += c));
      req.on('end', () => {
        if (u.pathname === '/api/health') return send(200, { ok: true, version: 'test' });
        if (u.pathname === '/api/profile') return send(200, PROFILE);
        if (u.pathname === '/api/contests/lookup') {
          const target = u.searchParams.get('url') || '';
          return apiMode === 'ok' && target.includes('/concours-test/') ? send(200, CONTEST) : send(404, { detail: 'none' });
        }
        if (u.pathname === '/api/contests/42/played' && req.method === 'POST') return send(200, { ...CONTEST, status: 'played', next_play_at: '2026-12-23T00:00:00' });
        if (u.pathname === '/api/contests/42' && req.method === 'PATCH') return send(200, { ...CONTEST, ...JSON.parse(body || '{}') });
        return send(404, {});
      });
    });
    srv.listen(0, '127.0.0.1', () => resolve(srv));
  });
}

(async () => {
  const srv = await startServer();
  const port = srv.address().port;
  const base = `http://127.0.0.1:${port}`;

  // Copie de test de l'extension (sans tests/) + host_permissions
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'ext-e2e-'));
  const extDir = path.join(tmp, 'ext');
  fs.cpSync(EXT_SRC, extDir, { recursive: true, filter: (s) => !s.includes(`${path.sep}tests`) && !s.includes(`${path.sep}tools`) });
  const mf = JSON.parse(fs.readFileSync(path.join(extDir, 'manifest.json'), 'utf8'));
  mf.host_permissions = ['http://127.0.0.1/*'];
  fs.writeFileSync(path.join(extDir, 'manifest.json'), JSON.stringify(mf, null, 2));

  const ctx = await chromium.launchPersistentContext(path.join(tmp, 'profile'), {
    headless: false,
    args: [`--disable-extensions-except=${extDir}`, `--load-extension=${extDir}`, '--no-sandbox'],
  });
  let failures = 0;
  const check = async (name, fn) => {
    try { await fn(); console.log('  ok  ', name); } catch (e) { failures++; console.log('  FAIL', name, '\n      ', e.message.split('\n')[0]); }
  };

  try {
    let [sw] = ctx.serviceWorkers();
    if (!sw) sw = await ctx.waitForEvent('serviceworker');
    const extId = new URL(sw.url()).host;
    const setSettings = (cfg) => sw.evaluate((c) => chrome.storage.local.set({ concoursSettings: c }), cfg);

    const page = await ctx.newPage();
    await page.goto(`${base}/concours-test/form.html`);
    const tabId = await sw.evaluate(async (pattern) => (await chrome.tabs.query({ url: pattern }))[0].id, `${base}/*`);

    const openPopup = async () => {
      const p = await ctx.newPage();
      p.on('dialog', (d) => d.accept());
      await p.goto(`chrome-extension://${extId}/popup.html?tab=${tabId}`);
      return p;
    };

    console.log('Scénario 1 : serveur OK, concours trouvé');
    await setSettings({ serverUrl: base, apiKey: API_KEY });
    let popup = await openPopup();
    await check('état Connecté', async () => { await popup.locator('#conn.ok').waitFor(); assert.match(await popup.locator('#conn').innerText(), /Connecté/); });
    await check('concours affiché', async () => {
      await popup.locator('#c-title').waitFor({ state: 'visible' });
      assert.equal(await popup.locator('#c-title').innerText(), CONTEST.title);
      assert.equal(await popup.locator('#c-answer').innerText(), 'Réponse 42');
    });

    await popup.click('#btn-prefill');
    await popup.locator('#summary').waitFor({ state: 'visible' });
    await page.bringToFront();
    await check('champs texte remplis', async () => {
      const v = (sel) => page.locator(sel).inputValue();
      assert.equal(await v('#prenom'), 'Claire');
      assert.equal(await v('#nom'), 'Martin');
      assert.equal(await v('#mail'), 'claire.martin@example.test');
      assert.equal(await v('#t1'), '0612345678');
      assert.equal(await v('#addr'), '12 rue des Lilas');
      assert.equal(await v('#cp'), '27460');
      assert.equal(await v('#ville'), 'Igoville');
      assert.equal(await v('#dn'), '07/03/1985');
    });
    await check('champ déjà rempli non écrasé', async () => assert.equal(await page.locator('#compl').inputValue(), 'Bât. B'));
    await check('selects (pays, jour/mois/année)', async () => {
      assert.equal(await page.locator('#pays').inputValue(), 'FR');
      assert.equal(await page.locator('#j').inputValue(), '7');
      assert.equal(await page.locator('#m').inputValue(), 'Mars');
      assert.equal(await page.locator('#a').inputValue(), '1985');
    });
    await check('civilité : radio « Madame » cochée via label visible, pas « Monsieur »', async () => {
      assert.equal(await page.locator('#civ-f').isChecked(), true);
      assert.equal(await page.locator('#civ-m').isChecked(), false);
    });
    await check('événements frameworks : état React/Vue mis à jour', async () => {
      const st = await page.evaluate(() => window.__state);
      assert.equal(st.prenom, 'Claire'); assert.equal(st.f_3, 'claire.martin@example.test');
      assert.equal(st.cp, '27460'); assert.equal(st.dn, '07/03/1985');
      assert.equal(st.pays, 'FR'); assert.equal(st.civilite, '2');
      assert.ok(!('compl' in st), 'compl ne devait pas être modifié');
    });
    await check('cases de consentement JAMAIS cochées, surlignées en rouge', async () => {
      for (const id of ['cgu', 'nl', 'part']) {
        assert.equal(await page.locator('#' + id).isChecked(), false, id);
        const etat = await page.evaluate((i) => document.getElementById(i).getAttribute('data-concours-etat'), id);
        assert.equal(etat, 'consentement', id);
      }
    });
    await check('pot de miel invisible non rempli', async () => assert.equal(await page.locator('#honeypot').inputValue(), ''));
    await check('champ inconnu surligné, vide', async () => {
      assert.equal(await page.locator('#q').inputValue(), '');
      assert.equal(await page.locator('#q').getAttribute('data-concours-etat'), 'inconnu');
    });
    await check('aucune soumission automatique', async () => assert.equal(await page.evaluate(() => window.__submitted), 0));
    await check('résumé du popup (consentement + CAPTCHA signalés)', async () => {
      const t = await popup.locator('#summary').innerText();
      assert.match(t, /champs? prérempli/);
      assert.match(t, /3 case\(s\) de consentement/);
      assert.match(t, /CAPTCHA détecté/);
    });
    await page.screenshot({ path: path.join(tmp, 'form-after.png'), fullPage: true });
    await popup.screenshot({ path: path.join(tmp, 'popup.png') });

    await check('re-préremplir : idempotent (pas de double événement)', async () => {
      const before = await page.evaluate(() => window.__events.length);
      await popup.bringToFront();
      await popup.click('#btn-prefill');
      await popup.locator('#btn-prefill:not([disabled])').waitFor();
      assert.equal(await page.evaluate(() => window.__events.length), before);
    });

    await check('Marquer joué -> POST /played', async () => {
      await popup.click('#btn-played');
      await popup.locator('#message.ok').waitFor();
      assert.ok(calls.includes('POST /api/contests/42/played'));
      assert.match(await popup.locator('#c-status').innerText(), /Joué/);
    });
    await check('Ignorer -> PATCH', async () => {
      await popup.click('#btn-ignore');
      await popup.locator('#c-status:has-text("Ignoré")').waitFor();
      assert.ok(calls.includes('PATCH /api/contests/42'));
    });
    await popup.close();

    console.log('Scénario 2 : aucun concours pour l\'onglet');
    apiMode = 'nocontest';
    popup = await openPopup();
    await check('message « Aucun concours » + préremplissage possible', async () => {
      await popup.locator('#no-contest').waitFor({ state: 'visible' });
      assert.equal(await popup.locator('#btn-prefill').isDisabled(), false);
      assert.equal(await popup.locator('#btn-played').isDisabled(), true);
    });
    await popup.close();
    apiMode = 'ok';

    console.log('Scénario 3 : clé API invalide');
    await setSettings({ serverUrl: base, apiKey: 'mauvaise' });
    popup = await openPopup();
    await check('« Clé invalide » + message', async () => {
      await popup.locator('#message').waitFor({ state: 'visible' });
      assert.match(await popup.locator('#conn').innerText(), /Clé invalide/);
      assert.match(await popup.locator('#message').innerText(), /Clé API refusée/);
    });
    await check('le préremplissage échoue proprement (rien rempli)', async () => {
      await page.reload();
      await popup.bringToFront();
      await popup.click('#btn-prefill');
      await popup.locator('#message:has-text("Clé API refusée")').waitFor();
      assert.equal(await page.locator('#prenom').inputValue(), '');
    });
    await popup.close();

    console.log('Scénario 4 : serveur injoignable');
    await setSettings({ serverUrl: 'http://127.0.0.1:9', apiKey: API_KEY });
    popup = await openPopup();
    await check('« Hors ligne » + message explicite', async () => {
      await popup.locator('#message:has-text("injoignable")').waitFor();
      assert.match(await popup.locator('#conn').innerText(), /Hors ligne/);
    });
    await popup.close();

    console.log('Scénario 5 : non configuré');
    await setSettings({ serverUrl: '', apiKey: '' });
    popup = await openPopup();
    await check('invite à ouvrir les options', async () => {
      await popup.locator('#btn-options').waitFor({ state: 'visible' });
      assert.match(await popup.locator('#conn').innerText(), /Non configuré/);
    });
    await popup.close();

    console.log('Scénario 6 : page d\'options (test de connexion)');
    const opt = await ctx.newPage();
    await opt.goto(`chrome-extension://${extId}/options.html`);
    await opt.fill('#serverUrl', base);
    await opt.fill('#apiKey', API_KEY);
    await opt.click('#btn-test');
    await check('test de connexion réussi', async () => {
      await opt.locator('#result.ok').waitFor();
      assert.match(await opt.locator('#result').innerText(), /Clé API valide/);
    });
    await opt.fill('#apiKey', 'x');
    await opt.click('#btn-test');
    await check('test de connexion : clé invalide signalée', async () => {
      await opt.locator('#result.err').waitFor();
      assert.match(await opt.locator('#result').innerText(), /Clé API refusée/);
    });
    console.log('Captures : ' + tmp);
  } finally {
    await ctx.close();
    srv.close();
  }
  console.log(failures ? `\n${failures} échec(s)` : '\nTous les scénarios e2e passent');
  process.exit(failures ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
