/**
 * Phase 33 · 最小 IndexedDB 替身（内存实现，零依赖）。
 *
 * 覆盖 ChatDB 实际使用的 API：
 *   open / onupgradeneeded / onsuccess / onerror / onblocked
 *   db.createObjectStore / objectStoreNames.contains / db.transaction / db.close
 *   store.createIndex / put / get / delete / clear / openCursor
 *   index.openCursor(range, direction)
 *   IDBKeyRange.bound / only / lowerBound / upperBound
 *   cursor.value / key / primaryKey / continue / delete
 *
 * 事务完成语义与浏览器一致：事务在其请求队列清空后异步触发 oncomplete，
 * 请求回调（微任务）里新发起的请求会把事务重新续上。
 */
'use strict';

function cmpKey(a, b) {
  const aArr = Array.isArray(a);
  const bArr = Array.isArray(b);
  if (aArr && bArr) {
    const n = Math.min(a.length, b.length);
    for (let i = 0; i < n; i++) {
      const c = cmpKey(a[i], b[i]);
      if (c !== 0) return c;
    }
    return a.length - b.length;
  }
  if (a === b) return 0;
  if (a === undefined || a === null) return -1;
  if (b === undefined || b === null) return 1;
  if (typeof a === 'number' && typeof b === 'number') return a - b;
  return String(a) < String(b) ? -1 : 1;
}

function inRange(key, range) {
  if (!range) return true;
  const lo = range.lower;
  const hi = range.upper;
  if (lo !== undefined) {
    const c = cmpKey(key, lo);
    if (c < 0 || (c === 0 && range.lowerOpen)) return false;
  }
  if (hi !== undefined) {
    const c = cmpKey(key, hi);
    if (c > 0 || (c === 0 && range.upperOpen)) return false;
  }
  return true;
}

const IDBKeyRange = {
  bound(lower, upper, lowerOpen = false, upperOpen = false) {
    return { lower, upper, lowerOpen, upperOpen };
  },
  only(value) { return { lower: value, upper: value, lowerOpen: false, upperOpen: false }; },
  lowerBound(lower, open = false) { return { lower, upper: undefined, lowerOpen: open, upperOpen: false }; },
  upperBound(upper, open = false) { return { lower: undefined, upper, lowerOpen: false, upperOpen: open }; },
};

function keyOf(record, keyPath) {
  if (Array.isArray(keyPath)) return keyPath.map((p) => record[p]);
  return record[keyPath];
}

function createIndexedDB(clock) {
  const databases = new Map(); // name -> { version, stores: Map<name,{keyPath,indexes:Map,records:Map}> }
  let blockNextUpgrade = false;

  // IndexedDB 的异步性用微任务模拟：测试里 await 即可推进，
  // 不需要（也不能）依赖假时钟，否则 await 会永久挂起。
  function delay(fn) { queueMicrotask(fn); }

  function makeRequest(result) {
    const req = { result, error: null, onsuccess: null, onerror: null };
    delay(() => { if (req.onsuccess) req.onsuccess({ target: req }); });
    return req;
  }

  class FakeIndex {
    constructor(store, name, keyPath, unique) {
      this.store = store;
      this.name = name;
      this.keyPath = keyPath;
      this.unique = unique;
    }
    _entries() {
      return [...this.store._records.values()]
        .map((rec) => ({ key: keyOf(rec, this.keyPath), value: rec }))
        .sort((a, b) => cmpKey(a.key, b.key));
    }
    openCursor(range, direction) {
      return this.store._openCursor(this._entries(), range, direction);
    }
  }

  class FakeObjectStore {
    constructor(name, keyPath, holder) {
      this.name = name;
      this.keyPath = keyPath;
      this._records = new Map();
      this._indexes = new Map();
      this._holder = holder;
    }
    get indexNames() { return { contains: (n) => this._indexes.has(n) }; }
    createIndex(name, keyPath, opts = {}) {
      const idx = new FakeIndex(this, name, keyPath, !!opts.unique);
      this._indexes.set(name, idx);
      return idx;
    }
    index(name) {
      const idx = this._indexes.get(name);
      if (!idx) throw new Error(`index not found: ${name}`);
      return idx;
    }
    _pk(record) {
      const k = keyOf(record, this.keyPath);
      return Array.isArray(k) ? JSON.stringify(k) : k;
    }
    put(record) {
      const req = { result: undefined, error: null, onsuccess: null, onerror: null };
      const tx = this._holder.current;
      if (tx) tx._begin();
      delay(() => {
        const k = this._pk(record);
        this._records.set(k, record);
        req.result = k;
        try { if (req.onsuccess) req.onsuccess({ target: req }); } finally { if (tx) tx._end(); }
      });
      return req;
    }
    get(key) {
      const req = { result: undefined, error: null, onsuccess: null, onerror: null };
      const tx = this._holder.current;
      if (tx) tx._begin();
      delay(() => {
        const k = Array.isArray(key) ? JSON.stringify(key) : key;
        req.result = this._records.get(k);
        try { if (req.onsuccess) req.onsuccess({ target: req }); } finally { if (tx) tx._end(); }
      });
      return req;
    }
    delete(key) {
      const req = { result: undefined, error: null, onsuccess: null, onerror: null };
      const tx = this._holder.current;
      if (tx) tx._begin();
      delay(() => {
        this._records.delete(Array.isArray(key) ? JSON.stringify(key) : key);
        try { if (req.onsuccess) req.onsuccess({ target: req }); } finally { if (tx) tx._end(); }
      });
      return req;
    }
    clear() {
      const req = { result: undefined, error: null, onsuccess: null, onerror: null };
      const tx = this._holder.current;
      if (tx) tx._begin();
      delay(() => {
        this._records.clear();
        try { if (req.onsuccess) req.onsuccess({ target: req }); } finally { if (tx) tx._end(); }
      });
      return req;
    }
    openCursor(range, direction) {
      return this._openCursor(
        [...this._records.values()]
          .map((rec) => ({ key: keyOf(rec, this.keyPath), value: rec }))
          .sort((a, b) => cmpKey(a.key, b.key)),
        range, direction);
    }
    _openCursor(entries, range, direction) {
      const req = { result: null, error: null, onsuccess: null, onerror: null };
      const holder = this._holder;
      const tx = holder.current;
      const list = entries.filter((e) => inRange(e.key, range));
      if (String(direction || '').toLowerCase() === 'prev') list.reverse();
      let i = 0;
      if (tx) tx._begin();

      const step = () => {
        delay(() => {
          if (i >= list.length) {
            req.result = null;
            try { if (req.onsuccess) req.onsuccess({ target: req }); } finally { if (tx) tx._end(); }
            return;
          }
          const entry = list[i++];
          const cursor = {
            key: entry.key,
            primaryKey: keyOf(entry.value, this.keyPath),
            value: entry.value,
            continue: () => step(),
            update: (rec) => {
              const k = Array.isArray(this.keyPath) ? JSON.stringify(cursor.primaryKey) : cursor.primaryKey;
              this._records.set(k, rec);
              cursor.value = rec;
            },
            delete: () => {
              this._records.delete(
                Array.isArray(this.keyPath) ? JSON.stringify(cursor.primaryKey) : cursor.primaryKey);
            },
          };
          req.result = cursor;
          try { if (req.onsuccess) req.onsuccess({ target: req }); } finally { if (tx) tx._end(); }
        });
      };
      step();
      return req;
    }
  }

  class FakeTransaction {
    constructor(db, storeNames, mode) {
      this.db = db;
      this.mode = mode;
      this._pending = 0;
      this._done = false;
      this.error = null;
      this.oncomplete = null;
      this.onerror = null;
      this._checkScheduled = false;
      this._scheduled = false;
      this._stores = new Map();
      const names = Array.isArray(storeNames) ? storeNames : [storeNames];
      for (const n of names) {
        const rec = db._db.stores.get(n);
        if (!rec) throw new Error(`store not found: ${n}`);
        const holder = { current: this, store: null };
        const store = new FakeObjectStore(n, rec.keyPath, holder);
        store._records = rec.records;
        store._indexes = rec.indexes;
        holder.store = store;
        this._stores.set(n, store);
      }
      // 事务在没有请求时也要异步完成
      this._scheduleCheck();
    }
    objectStore(name) {
      const s = this._stores.get(name);
      if (!s) throw new Error(`store not in transaction: ${name}`);
      return s;
    }
    _begin() {
      this._pending++;
      if (this._done) throw new Error('transaction already completed');
    }
    _end() {
      this._pending--;
      this._scheduleCheck();
    }
    _scheduleCheck() {
      if (this._scheduled) return;
      this._scheduled = true;
      // 两次 0ms 轮询：保证微任务里发起的后续请求先入队
      delay(() => {
        this._scheduled = false;
        if (this._pending > 0) { this._scheduleCheck(); return; }
        delay(() => {
          if (this._pending > 0) { this._scheduleCheck(); return; }
          this._complete();
        });
      });
    }
    _complete() {
      if (this._done) return;
      this._done = true;
      if (this.error) { if (this.onerror) this.onerror({ target: this }); }
      else if (this.oncomplete) this.oncomplete({ target: this });
    }
  }

  class FakeOpenRequest {
    constructor(name, version) {
      this.result = null;
      this.error = null;
      this.onsuccess = null;
      this.onerror = null;
      this.onupgradeneeded = null;
      this.onblocked = null;
      this._name = name;
      this._version = version;
    }
    _run() {
      const name = this._name;
      const version = this._version;
      let rec = databases.get(name);
      const oldVersion = rec ? rec.version : 0;
      if (!rec) {
        rec = { version: 0, stores: new Map() };
        databases.set(name, rec);
      }
      if (version < oldVersion) {
        this.error = new Error('VersionError');
        delay(() => { if (this.onerror) this.onerror({ target: this }); });
        return;
      }
      const db = {
        name,
        version: Math.max(version, oldVersion),
        objectStoreNames: { contains: (n) => rec.stores.has(n) },
        _db: rec,
        _closed: false,
        onversionchange: null,
        onclose: null,
        close() { this._closed = true; },
        createObjectStore(storeName, opts = {}) {
          const holder = { current: null };
          const store = new FakeObjectStore(storeName, opts.keyPath, holder);
          rec.stores.set(storeName, {
            keyPath: opts.keyPath,
            records: store._records,
            indexes: store._indexes,
          });
          return store;
        },
        transaction(storeNames, mode = 'readonly') {
          if (this._closed) throw new Error('InvalidStateError: database is closed');
          return new FakeTransaction(this, storeNames, mode);
        },
      };
      this.result = db;

      const upgrade = version > oldVersion;
      if (upgrade && blockNextUpgrade) {
        blockNextUpgrade = false;
        delay(() => { if (this.onblocked) this.onblocked({ target: this }); });
        // 仍继续升级，避免测试挂死；blocked 事件用于断言
      }

      if (upgrade) {
        // versionchange 事务：被测代码只用它访问刚创建的 store（例如 clear）。
        const upgradeTx = {
          objectStore(name) {
            if (!rec.stores.has(name)) throw new Error(`store not found: ${name}`);
            return db.transaction(name, 'versionchange').objectStore(name);
          },
        };
        delay(() => {
          const e = { target: { result: db, transaction: upgradeTx, oldVersion } };
          try { if (this.onupgradeneeded) this.onupgradeneeded(e); } catch (err) { this.error = err; }
          delay(() => {
            if (this.error) { if (this.onerror) this.onerror({ target: this }); return; }
            rec.version = db.version;
            if (this.onsuccess) this.onsuccess({ target: this });
          });
        });
      } else {
        delay(() => { if (this.onsuccess) this.onsuccess({ target: this }); });
      }
    }
  }

  const indexedDB = {
    open(name, version) {
      const req = new FakeOpenRequest(name, version);
      delay(() => req._run());
      return req;
    },
    deleteDatabase(name) {
      const req = { result: undefined, onsuccess: null, onerror: null };
      delay(() => {
        databases.delete(name);
        if (req.onsuccess) req.onsuccess({ target: req });
      });
      return req;
    },
    /** 测试辅助 */
    _databases: databases,
    _blockNextUpgrade() { blockNextUpgrade = true; },
    _dump(dbName, storeName) {
      const rec = databases.get(dbName);
      if (!rec) return [];
      const s = rec.stores.get(storeName);
      return s ? [...s.records.values()] : [];
    },
  };

  return indexedDB;
}

module.exports = { createIndexedDB, IDBKeyRange, cmpKey };
