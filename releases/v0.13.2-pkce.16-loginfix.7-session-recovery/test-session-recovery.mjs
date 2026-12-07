import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { test } from 'node:test';
import { runInNewContext } from 'node:vm';
import { resolve } from 'node:path';

const [component, frontend] = process.argv.slice(2);
const { transformSync } = createRequire(resolve(frontend, 'package.json'))('esbuild');
const source = readFileSync(component, 'utf8')
  .replace(/^import\s+[\s\S]*?;\r?\n/gm, '')
  .replace('export default function', 'function');
const { code } = transformSync(source, { loader: 'jsx' });

function fixture() {
  let index = 0, dirty = true, response, loginFailure = false, tree;
  const slots = [], events = {}, login = [], epoch = 'x'.repeat(32);
  const storage = new Map([['user', 'cached-user']]);
  const session = new Map();
  const store = (map) => ({
    getItem: (k) => map.get(k) ?? null,
    setItem: (k, v) => map.set(k, v),
    removeItem: (k) => map.delete(k),
  });
  const useState = (init) => {
    const i = index++;
    if (!(i in slots)) slots[i] = typeof init === 'function' ? init() : init;
    return [slots[i], (v) => { slots[i] = v; }];
  };
  const context = {
    crypto: { getRandomValues: (a) => a },
    React: { createElement: (type, props, ...children) => ({ type, props, children }) },
    useState, useRef: (current) => useState(() => ({ current }))[0],
    useContext: (key) => key === 'status'
      ? [{ status: { main_unified_web_login_enabled: true } }]
      : [null, () => {}],
    StatusContext: 'status', UserContext: 'user', useTranslation: () => ({ t: (s) => s }),
    useLocation: () => ({ pathname: '/console/token', search: '?x=1', hash: '#row' }),
    window: {
      location: { hostname: 'api.example' },
      addEventListener: (event, fn) => { events[event] = fn; },
      setInterval: () => 1, setTimeout: () => 1,
    },
    useEffect: (fn) => { if (dirty) context.effect = fn; },
    MAIN_ORIGIN: 'https://main.example', localStorage: store(storage), sessionStorage: store(session),
    clearUnifiedPrivateCache: () => storage.clear(),
    API: {
      get: async () => { if (response instanceof Error) throw response; return response; },
      post: async () => ({}),
    },
    startMainUnifiedLogin: async (...args) => {
      login.push(args);
      if (loginFailure) throw new Error('offline');
    },
  };
  runInNewContext(code + '\nthis.render = MainUnifiedBoundary;', context);
  const contentWindow = { postMessage() {} };
  const render = () => {
    index = 0;
    tree = context.render({ children: 'console' });
    if (dirty) {
      tree.children[0].props.ref.current = { contentWindow };
      dirty = false; context.effect();
    }
    return tree;
  };
  const includes = () => render().children.includes('console');
  const send = (fields = {}) => events.message({
    origin: context.MAIN_ORIGIN, source: contentWindow,
    data: { type: 'pl:unified-session', version: 1, request_id: '0'.repeat(32),
      available: true, authenticated: true, subject: 'user', auth_epoch: epoch, ...fields },
  });
  const setLocal = (authenticated, subject = 'user') => {
    response = { data: { success: true, data: { authenticated, subject } } };
  };
  const findButton = (node) => node?.type === 'button' ? node :
    node?.children?.map(findButton).find(Boolean);
  render();
  return { send, includes, setLocal, storage, login,
    fail: () => { response = new Error('offline'); },
    click: () => findButton(render()).props.onClick(),
    failLogin: () => { loginFailure = true; },
  };
}

test('same session and transient failures preserve the console and do not navigate', async () => {
  const f = fixture();
  f.setLocal(true);
  await f.send();
  await f.send();
  f.fail();
  await f.send();
  await f.send({ available: false });
  assert.equal(f.includes(), true);
  assert.equal(f.storage.get('user'), 'cached-user');
  assert.equal(f.login.length, 0);
});

test('expired session hides private content; only recovery click starts login, with original URL', async () => {
  const f = fixture();
  f.setLocal(false);
  await f.send();
  assert.equal(f.includes(), false);
  assert.equal(f.storage.has('user'), false);
  assert.equal(f.login.length, 0);
  f.failLogin();
  await f.click();
  await f.click();
  assert.deepEqual(f.login, [['/console/token?x=1#row', true], ['/console/token?x=1#row', true]]);
});

test('switch or sign-out discards the old user before the network reply', async () => {
  for (const state of [{ subject: 'other', auth_epoch: 'y'.repeat(32) }, { authenticated: false }]) {
    const f = fixture();
    f.setLocal(true);
    await f.send();
    f.fail();
    const work = f.send(state);
    assert.equal(f.storage.has('user'), false);
    assert.equal(f.includes(), false);
    await work;
    assert.equal(f.login.length, 0);
  }
});
