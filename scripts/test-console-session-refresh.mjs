import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';

const path = process.env.LOGIN_BOUNDARY_SOURCE ?? 'web/src/components/auth/MainUnifiedBoundary.jsx';
const file = fs.readFileSync(path, 'utf8');
const body = file.split('  useEffect(() => {\n')[1].split('\n  }, [enabled, bypass, dispatch, requestId]);')[0];
assert.ok(body.includes('window.addEventListener'));
const sandbox = new Function('ctx', `
const { enabled, bypass, MAIN_ORIGIN, requestId, frame, locationRef, window, sessionStorage,
  localStorage, API, clearUnifiedPrivateCache, dispatch, startMainUnifiedLogin, setError, setReady } = ctx;
${body}
`);

const e1 = 'a'.repeat(32);
const e2 = 'b'.repeat(32);
const localSession = (subject, authenticated = true) => ({ data: { success: true, data: { subject, authenticated } } });
const deferred = () => {
  let resolve, reject;
  const promise = new Promise((y, n) => { resolve = y; reject = n; });
  return { resolve, reject, promise };
};
function mount() {
  const origin = 'https://pingxingxian.space';
  const logs = { ready: false, errors: [], local: [], nav: [], get: 0, promises: [], clears: 0 };
  const frame = { current: { contentWindow: { postMessage() {} } } };
  const events = new Map();
  const storage = new Map();
  const sessionStorage = {
    getItem(key) { return storage.get(key) ?? null; },
    setItem(key, value) { storage.set(key, value); },
    removeItem(key) { storage.delete(key); },
  };
  let timer;
  sandbox({
    enabled: true, bypass: false, MAIN_ORIGIN: origin, requestId: 'session-check', frame, sessionStorage,
    locationRef: { current: { pathname: '/console/user', search: '', hash: '' } },
    window: {
      addEventListener(event, callback) { events.set(event, callback); },
      setInterval() {}, setTimeout(fn) { timer = fn; },
    },
    localStorage: { getItem: () => 'synthetic user' },
    API: {
      get: (path) => {
        assert.equal(path, '/api/user/unified/state');
        logs.get++;
        return logs.promises.shift() ?? Promise.resolve(localSession('A'));
      },
      post: (path) => { logs.local.push(path); return Promise.resolve(); },
    },
    clearUnifiedPrivateCache: () => { logs.clears++; },
    dispatch: () => {},
    startMainUnifiedLogin: async (path) => { logs.nav.push(path); },
    setReady: (v) => { logs.ready = v; },
    setError: (v) => { logs.errors.push(v); },
  });
  const event = (d = {}) => events.get('message')({
    origin,
    source: frame.current.contentWindow,
    data: {
      type: 'pl:unified-session', version: 1, request_id: 'session-check',
      available: true, authenticated: true, subject: 'A', auth_epoch: e1,
      ...d,
    },
  });
  return { logs, event, timeout: timer };
}

test('same proved subject and epoch stays mounted while still calling New API', async () => {
  const { logs, event } = mount();
  await event();
  assert.equal(logs.ready, true);
  const response = deferred();
  logs.promises.push(response.promise);
  const refresh = event();
  assert.equal(logs.ready, true);
  assert.equal(logs.get, 2);
  response.resolve(localSession('A'));
  await refresh;
  assert.equal(logs.ready, true);
  assert.deepEqual(logs.nav, []);
});
test('a new subject hides before its own check, and late old success cannot reopen', async () => {
  const { logs, event } = mount();
  await event();
  const old = deferred(), next = deferred();
  logs.promises.push(old.promise, next.promise);
  const refresh = event();
  await event({ subject: 'B' });
  assert.equal(logs.ready, false);
  old.resolve(localSession('A'));
  await refresh;
  assert.equal(logs.ready, false);
  next.resolve(localSession('A'));
  await new Promise(setImmediate);
  assert.equal(logs.ready, false);
  assert.deepEqual(logs.nav, ['/console/user']);
});
test('same subject with a changed epoch fails closed and keeps the single OIDC attempt guard', async () => {
  const { logs, event } = mount();
  await event();
  const response = deferred();
  logs.promises.push(response.promise);
  const newEpoch = event({ auth_epoch: e2 });
  assert.equal(logs.ready, false);
  response.resolve(localSession('A'));
  await newEpoch;
  assert.deepEqual(logs.nav, ['/console/user']);
  logs.promises.push(Promise.resolve(localSession('A', false)));
  await event({ auth_epoch: e2 });
  assert.equal(logs.ready, false);
  assert.equal(logs.nav.length, 1);
  assert.ok(logs.errors.at(-1));
});
test('failed or revoked same-session revalidation hides the private page', async () => {
  const { logs, event } = mount();
  await event();
  logs.promises.push(Promise.reject(Error('synthetic network error')));
  await event();
  assert.equal(logs.ready, false);
  assert.ok(logs.errors.at(-1));
  await event();
  assert.equal(logs.ready, true);
  logs.promises.push(Promise.resolve(localSession('A', false)));
  await event();
  assert.equal(logs.ready, false);
  assert.deepEqual(logs.nav, ['/console/user']);
});
test('logout immediately hides controls and clears the local session', async () => {
  const { logs, event } = mount();
  await event();
  const signedOut = event({ authenticated: false });
  assert.equal(logs.ready, false);
  await signedOut;
  assert.deepEqual(logs.local, ['/api/user/unified/local-clear']);
  assert.equal(logs.clears, 1);
  assert.deepEqual(logs.nav, []);
});
test('unavailable iframe drops queued state and stale revalidation', async () => {
  const { logs, event } = mount();
  await event();
  const old = deferred();
  logs.promises.push(old.promise);
  const refresh = event();
  await event({ subject: 'B' });
  await event({ available: false });
  old.resolve(localSession('A'));
  await refresh;
  assert.equal(logs.get, 2);
  assert.equal(logs.ready, false);
  assert.ok(logs.errors.at(-1));
});
test('malformed reply does not suppress the initial missing-iframe timeout', async () => {
  const { logs, event, timeout } = mount();
  await event({ auth_epoch: 'invalid' });
  timeout();
  assert.equal(logs.get, 0);
  assert.ok(logs.errors.at(-1));
});
