// Tests du client API (sans réseau : fetch simulé).
const test = require('node:test');
const assert = require('node:assert/strict');
const { ApiError, normalizeServerUrl, originPattern, createClient } = require('../api.js');

const resp = (status, body) => ({
  status, ok: status >= 200 && status < 300,
  json: async () => { if (body === undefined) throw new SyntaxError('no json'); return body; },
});

test('normalizeServerUrl', () => {
  assert.equal(normalizeServerUrl('192.168.1.20:8080').url, 'http://192.168.1.20:8080');
  assert.equal(normalizeServerUrl(' https://nas.local/ ').url, 'https://nas.local');
  assert.equal(normalizeServerUrl('http://nas/concours/').url, 'http://nas/concours');
  assert.equal(originPattern('http://nas:8080/app'), 'http://nas:8080/*');
  assert.throws(() => normalizeServerUrl(''), (e) => e.code === 'invalid_url');
  assert.throws(() => normalizeServerUrl('ftp://nas'), (e) => e.code === 'invalid_url');
});

test('en-tête X-API-Key et URL de lookup encodée', async () => {
  let seen;
  const c = createClient({ baseUrl: 'http://s/', apiKey: 'K', fetchImpl: async (u, o) => { seen = { u, o }; return resp(200, { id: 1 }); } });
  await c.lookup('https://x.fr/a?b=1&c=2');
  assert.equal(seen.u, 'http://s/api/contests/lookup?url=' + encodeURIComponent('https://x.fr/a?b=1&c=2'));
  assert.equal(seen.o.headers['X-API-Key'], 'K');
  assert.equal(seen.o.credentials, 'omit');
});

test('lookup 404 -> null (aucun concours)', async () => {
  const c = createClient({ baseUrl: 'http://s', apiKey: 'K', fetchImpl: async () => resp(404, { detail: 'x' }) });
  assert.equal(await c.lookup('https://x.fr'), null);
});

test('clé invalide 401/403', async () => {
  for (const st of [401, 403]) {
    const c = createClient({ baseUrl: 'http://s', apiKey: 'bad', fetchImpl: async () => resp(st, {}) });
    await assert.rejects(c.getProfile(), (e) => e instanceof ApiError && e.code === 'unauthorized');
  }
});

test('serveur injoignable', async () => {
  const c = createClient({ baseUrl: 'http://s', apiKey: 'K', fetchImpl: async () => { throw new TypeError('Failed to fetch'); } });
  await assert.rejects(c.health(), (e) => e.code === 'unreachable');
});

test('délai dépassé', async () => {
  const fetchImpl = (u, o) => new Promise((_, rej) => o.signal.addEventListener('abort', () => { const e = new Error('abort'); e.name = 'AbortError'; rej(e); }));
  const c = createClient({ baseUrl: 'http://s', apiKey: 'K', fetchImpl, timeoutMs: 20 });
  await assert.rejects(c.health(), (e) => e.code === 'timeout');
});

test('erreur 500 et réponse non JSON', async () => {
  let c = createClient({ baseUrl: 'http://s', apiKey: 'K', fetchImpl: async () => resp(500, {}) });
  await assert.rejects(c.health(), (e) => e.code === 'http' && e.status === 500);
  c = createClient({ baseUrl: 'http://s', apiKey: 'K', fetchImpl: async () => resp(200, undefined) });
  await assert.rejects(c.health(), (e) => e.code === 'invalid_response');
});

test('non configuré', async () => {
  const c = createClient({ baseUrl: '', apiKey: '', fetchImpl: async () => resp(200, {}) });
  await assert.rejects(c.health(), (e) => e.code === 'not_configured');
});

test('markPlayed / patchContest : méthodes et corps', async () => {
  const calls = [];
  const c = createClient({ baseUrl: 'http://s', apiKey: 'K', fetchImpl: async (u, o) => { calls.push([o.method, u, o.body]); return resp(200, {}); } });
  await c.markPlayed(7);
  await c.patchContest(7, { status: 'ignored' });
  assert.deepEqual(calls[0], ['POST', 'http://s/api/contests/7/played', '{}']);
  assert.deepEqual(calls[1], ['PATCH', 'http://s/api/contests/7', '{"status":"ignored"}']);
});
