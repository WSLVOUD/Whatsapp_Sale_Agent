/**
 * Phase 33 · 最小 DOM 替身（只覆盖被测前端代码实际用到的 API）。
 *
 * 支持：元素树、id 索引、classList、dataset、style、textContent、innerHTML、
 *       appendChild/removeChild、addEventListener/dispatchEvent、closest、matches、
 *       querySelector(All) 的常用子集（tag / .class / #id / [attr] / [attr="v"]，
 *       逗号并列，后代组合）。
 *
 * 不实现：HTML 解析（innerHTML 仅保存字符串）、布局、CSS 计算、真实事件冒泡。
 */
'use strict';

function parseCompound(text) {
  const out = { tag: null, id: null, classes: [], attrs: [] };
  let rest = text.trim();
  if (!rest) return out;
  const tagMatch = /^([a-zA-Z][\w-]*)/.exec(rest);
  if (tagMatch) { out.tag = tagMatch[1].toLowerCase(); rest = rest.slice(tagMatch[0].length); }
  const re = /([.#])([\w-]+)|\[([\w-]+)(?:=(?:"([^"]*)"|'([^']*)'|([^\]]+)))?\]/g;
  let m;
  while ((m = re.exec(rest))) {
    if (m[1] === '.') out.classes.push(m[2]);
    else if (m[1] === '#') out.id = m[2];
    else out.attrs.push({ name: m[3], value: m[4] ?? m[5] ?? m[6] ?? null });
  }
  return out;
}

function matchCompound(el, c) {
  if (!el || el.nodeType !== 1) return false;
  if (c.tag && el.tagName.toLowerCase() !== c.tag) return false;
  if (c.id && el.id !== c.id) return false;
  for (const cls of c.classes) if (!el.classList.contains(cls)) return false;
  for (const a of c.attrs) {
    const v = el.getAttribute(a.name);
    if (v === null) return false;
    if (a.value !== null && String(v) !== a.value) return false;
  }
  return true;
}

function parseSelector(selector) {
  return String(selector).split(',').map((group) =>
    group.trim().split(/\s+/).filter(Boolean).map(parseCompound)
  ).filter((g) => g.length);
}

function matchesSelector(el, selector) {
  const groups = parseSelector(selector);
  return groups.some((parts) => {
    let node = el;
    let i = parts.length - 1;
    if (!matchCompound(node, parts[i])) return false;
    i--;
    node = node.parentNode;
    while (i >= 0) {
      let found = false;
      while (node && node.nodeType === 1) {
        if (matchCompound(node, parts[i])) { found = true; break; }
        node = node.parentNode;
      }
      if (!found) return false;
      i--;
      node = node.parentNode;
    }
    return true;
  });
}

function walk(root, fn) {
  for (const child of root.childNodes.slice()) {
    if (child.nodeType !== 1) continue;
    fn(child);
    walk(child, fn);
  }
}

class ClassList {
  constructor(el) { this._el = el; }
  _set() { return new Set(String(this._el.className || '').split(/\s+/).filter(Boolean)); }
  _save(s) { this._el.className = [...s].join(' '); }
  add(...names) { const s = this._set(); names.forEach((n) => s.add(n)); this._save(s); }
  remove(...names) { const s = this._set(); names.forEach((n) => s.delete(n)); this._save(s); }
  contains(name) { return this._set().has(name); }
  toggle(name, force) {
    const has = this.contains(name);
    const want = force === undefined ? !has : !!force;
    if (want) this.add(name); else this.remove(name);
    return want;
  }
  get value() { return this._el.className; }
}

class Element {
  constructor(tag, doc) {
    this.nodeType = 1;
    this.tagName = String(tag || 'div').toUpperCase();
    this.ownerDocument = doc;
    this.id = '';
    this.className = '';
    this.classList = new ClassList(this);
    this.style = {};
    this.dataset = {};
    this.attributes = new Map();
    this.childNodes = [];
    this.parentNode = null;
    this.textContent = '';
    this.value = '';
    this.checked = false;
    this.disabled = false;
    this.hidden = false;
    this.scrollTop = 0;
    this.scrollHeight = 0;
    this.clientHeight = 0;
    this.title = '';
    this.src = '';
    this.href = '';
    this.type = '';
    this._html = '';
    this._listeners = new Map();
    this._connected = false;
  }

  get children() { return this.childNodes.filter((n) => n.nodeType === 1); }
  get firstChild() { return this.childNodes[0] || null; }
  get isConnected() { return this._connected; }

  get innerHTML() { return this._html; }
  set innerHTML(v) {
    this._html = String(v ?? '');
    for (const c of this.childNodes) c.parentNode = null;
    this.childNodes = [];
  }

  set textContent(v) {
    this._text = String(v ?? '');
    for (const c of this.childNodes) c.parentNode = null;
    this.childNodes = [];
  }
  get textContent() {
    if (this.childNodes.length) return this._text + this.childNodes.map((c) => c.textContent).join('');
    return this._text || '';
  }

  appendChild(child) {
    if (!child) return child;
    if (child.parentNode) child.parentNode.removeChild(child);
    child.parentNode = this;
    this.childNodes.push(child);
    this._connect(child);
    return child;
  }

  insertBefore(child, ref) {
    if (!ref) return this.appendChild(child);
    const i = this.childNodes.indexOf(ref);
    if (child.parentNode) child.parentNode.removeChild(child);
    child.parentNode = this;
    this.childNodes.splice(i < 0 ? this.childNodes.length : i, 0, child);
    this._connect(child);
    return child;
  }

  removeChild(child) {
    const i = this.childNodes.indexOf(child);
    if (i >= 0) this.childNodes.splice(i, 1);
    child.parentNode = null;
    child._disconnect();
    return child;
  }

  remove() { if (this.parentNode) this.parentNode.removeChild(this); }

  _connect(node) {
    node._connected = true;
    if (node.id && this.ownerDocument) this.ownerDocument._index.set(node.id, node);
    if (node.childNodes) node.childNodes.forEach((c) => this._connect(c));
  }

  _disconnect() {
    this._connected = false;
    if (this.id && this.ownerDocument) this.ownerDocument._index.delete(this.id);
    this.childNodes.forEach((c) => c._disconnect());
  }

  setAttribute(name, value) {
    this.attributes.set(String(name), String(value));
    if (name === 'id') {
      this.id = String(value);
      if (this.ownerDocument) this.ownerDocument._index.set(this.id, this);
    }
    if (name === 'class') this.className = String(value);
    if (name.startsWith('data-')) {
      const key = name.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
      this.dataset[key] = String(value);
    }
  }
  getAttribute(name) {
    if (name === 'id') return this.id || null;
    if (name === 'class') return this.className || null;
    return this.attributes.has(String(name)) ? this.attributes.get(String(name)) : null;
  }
  hasAttribute(name) { return this.getAttribute(name) !== null; }
  removeAttribute(name) { this.attributes.delete(String(name)); }

  matches(sel) { return matchesSelector(this, sel); }
  closest(sel) {
    let n = this;
    while (n && n.nodeType === 1) {
      if (matchesSelector(n, sel)) return n;
      n = n.parentNode;
    }
    return null;
  }
  contains(other) {
    let n = other;
    while (n) { if (n === this) return true; n = n.parentNode; }
    return false;
  }
  querySelector(sel) {
    let found = null;
    walk(this, (el) => { if (!found && matchesSelector(el, sel)) found = el; });
    return found;
  }
  querySelectorAll(sel) {
    const out = [];
    walk(this, (el) => { if (matchesSelector(el, sel)) out.push(el); });
    return out;
  }
  focus() {}

  addEventListener(type, fn) {
    if (!this._listeners.has(type)) this._listeners.set(type, []);
    this._listeners.get(type).push(fn);
  }
  removeEventListener(type, fn) {
    const list = this._listeners.get(type);
    if (!list) return;
    const i = list.indexOf(fn);
    if (i >= 0) list.splice(i, 1);
  }
  dispatchEvent(event) {
    const ev = Object.assign({ type: '', target: this, preventDefault() {}, stopPropagation() {} }, event || {});
    const list = (this._listeners.get(ev.type) || []).slice();
    for (const fn of list) fn.call(this, ev);
    return true;
  }
  click() {
    this.dispatchEvent({ type: 'click' });
    let n = this.parentNode;
    while (n && n.nodeType === 1) {
      const ev = { type: 'click', target: this, preventDefault() {}, stopPropagation() {} };
      for (const fn of (n._listeners.get('click') || []).slice()) fn.call(n, ev);
      n = n.parentNode;
    }
  }
}

function createDocument(clock) {
  const index = new Map();

  const document = {
    nodeType: 9,
    hidden: false,
    visibilityState: 'visible',
    readyState: 'complete',
    title: '',
    _index: index,
    _listeners: new Map(),
    createElement(tag) { return new Element(tag, document); },
    createTextNode(text) {
      return { nodeType: 3, textContent: String(text ?? ''), parentNode: null };
    },
    getElementById(id) {
      const el = index.get(String(id));
      if (el && el.isConnected) return el;
      return null;
    },
    querySelector(sel) { return document.body ? document.body.querySelector(sel) : null; },
    querySelectorAll(sel) { return document.body ? document.body.querySelectorAll(sel) : []; },
    addEventListener(type, fn) {
      if (!document._listeners.has(type)) document._listeners.set(type, []);
      document._listeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const list = document._listeners.get(type);
      if (!list) return;
      const i = list.indexOf(fn);
      if (i >= 0) list.splice(i, 1);
    },
    dispatchEvent(event) {
      const ev = Object.assign({ type: '', preventDefault() {}, stopPropagation() {} }, event || {});
      for (const fn of (document._listeners.get(ev.type) || []).slice()) fn(ev);
      return true;
    },
    /** 注册一个带 id 的元素到 body，便于测试直接 getElementById。 */
    mount(id, opts = {}) {
      const el = document.createElement(opts.tag || 'div');
      el.id = id;
      if (opts.className) el.className = opts.className;
      if (opts.html !== undefined) el.innerHTML = opts.html;
      if (opts.style) Object.assign(el.style, opts.style);
      document.body.appendChild(el);
      index.set(id, el);
      return el;
    },
    setHidden(hidden) {
      document.hidden = !!hidden;
      document.visibilityState = hidden ? 'hidden' : 'visible';
      document.dispatchEvent({ type: 'visibilitychange' });
    },
  };

  document.body = new Element('body', document);
  document.documentElement = Object.assign(new Element('html', document), {});
  document.body.appendChild(document.documentElement);

  globalThis.__testClock = clock;
  return { document, Element };
}

module.exports = { createDocument, Element, matchesSelector };
