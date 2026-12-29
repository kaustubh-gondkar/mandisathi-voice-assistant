// Run with: node --test tests/voice_ui.test.cjs (no browser or npm packages needed).
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function setup() {
  const html = fs.readFileSync(path.join(__dirname, '../app/static/index.html'), 'utf8');
  const source = html.match(/<script>([\s\S]*?)<\/script>/)?.[1];
  assert.ok(source, 'inline UI script exists');
  const elements = new Map();
  let now = 0;
  let nextTimer = 0;
  const timers = new Map();
  const calls = [];
  const engines = [];
  const logs = [];

  class Element {
    constructor(id = '') {
      this.id = id;
      this.hidden = false;
      this.disabled = false;
      this.children = [];
      this.listeners = new Map();
      this.attributes = new Map();
      this.classList = { toggle() {}, add() {}, remove() {} };
      this.textContent = '';
    }
    addEventListener(type, callback) { this.listeners.set(type, callback); }
    dispatch(type, event = {}) { this.listeners.get(type)?.(event); }
    setAttribute(key, value) { this.attributes.set(key, value); }
    append(child) { this.children.push(child); }
    remove() {}
    querySelectorAll(selector) { return selector === 'p' ? this.children.filter((item) => item.tag === 'p') : []; }
    querySelector(selector) {
      if (selector !== 'p') return null;
      const item = this.querySelectorAll('p')[0];
      if (item) item.remove = () => { this.children.splice(this.children.indexOf(item), 1); };
      return item;
    }
    replaceChildren() { this.children = []; }
    focus() { this.focused = true; }
    closest() { return null; }
    pause() {}
    load() {}
    play() { return Promise.resolve(); }
    removeAttribute(key) { this.attributes.delete(key); }
  }
  function get(id) {
    if (!elements.has(id)) elements.set(id, new Element(id));
    return elements.get(id);
  }
  class Recognition {
    constructor() { engines.push(this); }
    start() { this.started = true; }
    stop() { this.stopped = true; } // Browser delivers onend asynchronously.
    end() { this.onend?.(); }
    result(text, isFinal = false) {
      this.onresult?.({ results: [{ isFinal, 0: { transcript: text } }] });
    }
    error(code) { this.onerror?.({ error: code }); }
    speechStart() { this.onspeechstart?.(); }
    speechEnd() { this.onspeechend?.(); }
  }
  const documentListeners = new Map();
  const document = {
    getElementById: get,
    querySelectorAll: () => [],
    createElement(tag) { const element = new Element(); element.tag = tag; return element; },
    addEventListener(type, callback) { documentListeners.set(type, callback); }
  };
  const window = { SpeechRecognition: Recognition, addEventListener() {} };
  const context = {
    document, window, Element,
    console: { warn(...args) { logs.push(args); }, info(...args) { logs.push(args); } },
    Intl, URL,
    setTimeout(fn, delay) { const id = ++nextTimer; timers.set(id, { at: now + delay, fn }); return id; },
    clearTimeout(id) { timers.delete(id); },
    fetch(url, options) {
      calls.push({ url, body: JSON.parse(options.body) });
      return Promise.resolve({
        ok: true,
        json: async () => ({ status: 'no_arrivals', message: 'No arrivals today', query: { reply_language: 'en' } })
      });
    }
  };
  vm.runInNewContext(source, context);
  return {
    get, engines, calls, logs,
    clickMic() { get('mic').dispatch('click', { detail: 1 }); },
    key(type, target = new Element()) {
      let prevented = false;
      documentListeners.get(type)({
        code: 'Space', repeat: false, target, preventDefault() { prevented = true; }
      });
      return prevented;
    },
    advance(ms) {
      const until = now + ms;
      while (true) {
        const due = [...timers.entries()].filter(([, item]) => item.at <= until).sort((a, b) => a[1].at - b[1].at)[0];
        if (!due) break;
        now = due[1].at;
        timers.delete(due[0]);
        due[1].fn();
      }
      now = until;
    }
  };
}

test('single tap survives the browser ending recognition after one second', () => {
  const ui = setup();
  ui.clickMic();
  assert.equal(ui.get('mic').attributes.get('aria-pressed'), 'true');
  assert.equal(ui.engines[0].continuous, true);
  ui.advance(1000);
  ui.engines[0].end();
  assert.equal(ui.get('mic').attributes.get('aria-pressed'), 'true');
  assert.equal(ui.calls.length, 0);
  ui.advance(200);
  assert.equal(ui.engines.length, 2);
  ui.engines[1].result('Nashik onion prices', true);
  ui.advance(2699);
  assert.equal(ui.engines[1].stopped, undefined);
  ui.advance(1);
  assert.equal(ui.engines[1].stopped, true);
  ui.engines[1].end();
  assert.equal(ui.calls.length, 1);
  assert.equal(ui.calls[0].body.text, 'Nashik onion prices');
  assert.equal(ui.get('mic').attributes.get('aria-pressed'), 'false');
  assert.match(ui.get('mic-events').textContent + ui.get('mic-events').children.map((child) => child.textContent).join(' '), /recognition\.onend/);
});

test('selected UI language is sent with voice questions', () => {
  const ui = setup();
  ui.get('language').value = 'hi-IN';
  ui.clickMic();
  ui.engines[0].result('Nashik mein pyaaz ka bhav', true);
  ui.clickMic();
  ui.engines[0].end();
  assert.equal(ui.calls[0].body.language_hint, 'hi-IN');
  assert.equal(ui.calls[0].body.text, 'Nashik mein pyaaz ka bhav');
});

test('selected UI language is sent with typed questions', () => {
  const ui = setup();
  ui.get('language').value = 'mr-IN';
  ui.get('query-input').value = 'नाशिक मध्ये आज कांद्याचा भाव काय आहे';
  ui.get('query-form').dispatch('submit', { preventDefault() {} });
  assert.equal(ui.calls[0].body.language_hint, 'mr-IN');
  assert.equal(ui.calls[0].body.text, 'नाशिक मध्ये आज कांद्याचा भाव काय आहे');
});

test('no-speech error retries without closing a tapped session', () => {
  const ui = setup();
  ui.clickMic();
  ui.engines[0].error('no-speech');
  ui.engines[0].end();
  assert.equal(ui.get('error').hidden, true);
  assert.equal(ui.get('mic').attributes.get('aria-pressed'), 'true');
  ui.advance(200);
  assert.equal(ui.engines.length, 2);
  assert.match(ui.get('mic-events').children.map((child) => child.textContent).join(' '), /recognition\.onerror: no-speech/);
});

test('speech activity resets the 2.7 second silence timer', () => {
  const ui = setup();
  ui.clickMic();
  ui.engines[0].result('onion');
  ui.advance(2500);
  ui.engines[0].result('onion prices');
  ui.advance(2699);
  assert.equal(ui.engines[0].stopped, undefined);
  ui.advance(1);
  assert.equal(ui.engines[0].stopped, true);
});

test('speechstart keeps the mic open while speaking and speechend starts silence timeout', () => {
  const ui = setup();
  ui.clickMic();
  ui.engines[0].speechStart();
  ui.engines[0].result('onion prices');
  ui.advance(5000);
  assert.equal(ui.engines[0].stopped, undefined);
  ui.engines[0].speechEnd();
  ui.advance(2699);
  assert.equal(ui.engines[0].stopped, undefined);
  ui.advance(1);
  assert.equal(ui.engines[0].stopped, true);
});

test('second tap finishes once, including an interim transcript', () => {
  const ui = setup();
  ui.clickMic();
  ui.engines[0].result('onion in Nashik');
  ui.clickMic();
  assert.equal(ui.engines[0].stopped, true);
  ui.engines[0].end();
  assert.equal(ui.calls.length, 1);
  assert.equal(ui.calls[0].body.text, 'onion in Nashik');
  ui.advance(5000);
  assert.equal(ui.engines.length, 1);
  assert.equal(ui.calls.length, 1);
});

test('holding Space is push-to-talk, including through native recognition ends', () => {
  const ui = setup();
  assert.equal(ui.key('keydown'), true);
  ui.engines[0].result('potato prices', true);
  ui.engines[0].end();
  ui.advance(3000); // No silence timeout while Space remains held.
  assert.equal(ui.engines.length, 2);
  assert.equal(ui.calls.length, 0);
  assert.equal(ui.key('keyup'), true);
  ui.engines[1].end();
  assert.equal(ui.calls.length, 1);
  assert.equal(ui.calls[0].body.text, 'potato prices');
});

test('Space held while mic is focused does not also trigger a button click', () => {
  const ui = setup();
  const mic = ui.get('mic');
  assert.equal(ui.key('keydown', mic), true);
  ui.engines[0].result('prices', true);
  assert.equal(ui.key('keyup', mic), true);
  mic.dispatch('click', { detail: 0 }); // Some browsers synthesize a click on keyup.
  assert.equal(ui.engines[0].stopped, true);
  ui.engines[0].end();
  assert.equal(ui.calls.length, 1);
  assert.equal(ui.engines.length, 1);
});

test('Space in text input does not trigger mic, and fatal errors are visible', () => {
  const ui = setup();
  const field = ui.get('query-input');
  field.closest = () => field;
  assert.equal(ui.key('keydown', field), false);
  assert.equal(ui.engines.length, 0);
  ui.clickMic();
  ui.engines[0].error('not-allowed');
  ui.engines[0].end();
  assert.equal(ui.get('mic').attributes.get('aria-pressed'), 'false');
  assert.match(ui.get('error').textContent, /blocked/);
  assert.match(ui.get('mic-events').children.map((child) => child.textContent).join(' '), /recognition\.onerror: not-allowed/);
  assert.ok(ui.logs.length >= 2);
  ui.advance(3000);
  assert.equal(ui.engines.length, 1);
});
