// Copyright 2026 蜂元科技（郑州）有限责任公司
// SPDX-License-Identifier: Apache-2.0
/*
 * SimFactory 设备适配器 SDK（Node.js，SDAP v1）。零依赖，CommonJS；stdio 模式 Node 18+，WebSocket 模式 Node 22+（用自带的全局 WebSocket）。
 * 协议说明见 docs/adapter-protocol.md，行为和 Python 版 simfactory_adapter.py 一致。这个文件可以直接拷进你的工程。
 *
 * 写一个驱动只要四个方法（可以是 async，也可以是普通函数）：
 *
 *   const { Adapter, Driver } = require('./simfactory-adapter');
 *   class MyDriver extends Driver {
 *     static type = 'my_device';                 // 驱动类型（全局唯一，小写字母、数字、_ . -）
 *     static label = '我的设备';
 *     static caps = ['read', 'write'];
 *     static configSchema = { type: 'object', required: ['host'], properties: { host: { type: 'string', title: 'IP' } } };
 *     static addressHelp = '变量名，如 R[1]';
 *     async open(config) {}                     // 连设备；失败抛异常（会按 1 / 2 / 5 / 10 s 重试）
 *     async read(tags) { return {}; }           // tags: {点名: Tag}；返回 {点名: 值} 或 {点名: [值, 质量, 设备时间戳 ms]}
 *     async write(items) { return {}; }         // items: [[点名, 值]]；返回 {点名: ''（成功）或错误说明}
 *     async close() {}
 *   }
 *   new Adapter('my-adapter', '我的适配器', '1.0.0').add(MyDriver).run();
 *
 * 运行：
 *   node my_adapter.js                                                        # stdio：由 SimFactory 拉起
 *   node my_adapter.js --server ws://主机:8800/api/adapter/v1 --token vf_xxx   # WebSocket：适配器拨入（令牌走 ?token=）
 *   环境变量 SDAP_URL / SDAP_TOKEN 等同于 --server / --token。
 * stdio 模式下 console.log 会被转到 stderr（stdout 只走协议），放心打日志。
 */
'use strict';

const readline = require('readline');

const PROTOCOL = 'sdap/1';
const VERSION = '1.0.0';
const FULL_EVERY_MS = 5000;
const BACKOFF = [1000, 2000, 5000, 10000];
const QUALITIES = ['good', 'uncertain', 'bad', 'stale'];

const nowMs = () => Date.now();
const mono = () => performance.now();
const delay = (ms) => new Promise((r) => setTimeout(r, ms));
const errText = (e) => (e instanceof Error ? `${e.name}: ${e.message}` : String(e));
const isNum = (v) => typeof v === 'number' && Number.isFinite(v);
const entries = (x) => (x instanceof Map ? [...x.entries()] : Object.entries(x || {}));
const same = (a, b) => a === b || (typeof a === 'object' && a !== null && JSON.stringify(a) === JSON.stringify(b));
const dict = () => Object.create(null);
const stderr = (s) => process.stderr.write(`[sdap] ${s}\n`);

class TimeoutError extends Error {
  constructor(msg) { super(msg); this.name = 'TimeoutError'; }
}

class NotSupportedError extends Error {
  constructor(msg = 'not supported') { super(msg); this.name = 'NotSupportedError'; }
}

/** fn() 的结果，超过 ms 毫秒抛 TimeoutError（fn 同步抛异常也会变成 reject）。 */
function withTimeout(fn, ms) {
  let timer;
  return Promise.race([
    new Promise((resolve) => resolve(fn())).finally(() => clearTimeout(timer)),
    new Promise((_, reject) => { timer = setTimeout(() => reject(new TimeoutError(`timed out after ${ms} ms`)), ms); }),
  ]);
}

/** 简单的异步队列：push 进来，await next() 取出。 */
class Inbox {
  constructor() { this.items = []; this.waiters = []; }
  push(x) { const w = this.waiters.shift(); if (w) w(x); else this.items.push(x); }
  next() { return this.items.length ? Promise.resolve(this.items.shift()) : new Promise((r) => this.waiters.push(r)); }
}

/** 一个点：name 点名，address 地址，dtype 类型（BOOL / INT / DINT / REAL / STRING …），access r / w / rw，scanMs 扫描周期。 */
class Tag {
  constructor(d) {
    this.name = String(d.tag || d.name || '');
    this.address = String(d.address || '');
    this.dtype = String(d.dtype || 'BOOL').toUpperCase();
    this.access = String(d.access || 'r');
    this.scanMs = parseInt(d.scan_ms, 10) || 0;
    this.deadband = Number(d.deadband) || 0;
  }
  get readable() { return this.access.includes('r'); }
  get writable() { return this.access.includes('w'); }
}

/** 驱动基类：一个对象 = 一条连接。子类实现 open / read / write / close，按需覆盖 checkAddress、browse。 */
class Driver {
  static type = '';
  static label = '';
  static caps = ['read', 'write'];
  static configSchema = { type: 'object', properties: {} };
  static addressHelp = '';
  static tagTemplates = [];

  constructor(connId, adapter) {
    this.connId = connId;
    this.adapter = adapter;
    this.config = {};
    this.tags = dict();
  }

  // ---- 子类实现
  async open(config) {}                                     // eslint-disable-line no-unused-vars
  async read(tags) { return {}; }                           // eslint-disable-line no-unused-vars
  async write(items) { return Object.fromEntries(items.map(([n]) => [n, 'not supported'])); }
  async close() {}
  /** '' = 地址合法，否则返回错误说明（define 时逐点调用）。 */
  checkAddress(tag) { return tag.address.trim() ? '' : 'empty address'; }
  async browse(path) { throw new NotSupportedError('browse not supported'); } // eslint-disable-line no-unused-vars

  // ---- 给子类用的小工具
  log(level, msg) { this.adapter.emit({ op: 'log', level, msg: String(msg), conn: this.connId }); }

  /** 原始报文给 SimFactory 的报文查看器（可选）：dir 'tx' / 'rx'，data 是 Buffer / Uint8Array 或字符串。 */
  trace(dir, data, text = '') {
    const d = { op: 'trace', conn: this.connId, dir, t: nowMs(), text };
    if (data instanceof Uint8Array || data instanceof ArrayBuffer) d.hex = Buffer.from(data).toString('hex');
    else d.text = text || String(data);
    this.adapter.emit(d);
  }

  static describe() {
    return { type: this.type, label: this.label || this.type, caps: [...this.caps], config_schema: this.configSchema,
      address_help: this.addressHelp, tag_templates: [...this.tagTemplates] };
  }
}

/** 一条打开的连接：驱动实例 + 扫描循环 + 看门狗状态。 */
class Conn {
  constructor(ad, cid, Cls, config) {
    this.ad = ad;
    this.id = cid;
    this.drv = new Cls(cid, ad);
    this.drv.config = { ...(config || {}) };
    this.tags = dict();
    this.last = new Map();
    this.fullT = -Infinity;
    this.task = null;
    this.running = false;
    this.opened = false;
    this.state = '';
    this.error = '';
    this.watchdogMs = 0;
    this.safe = [];
    this.tripped = false;
    this.timer = null;
    this.wake = null;
  }

  status(state, error = '') {
    if (state !== this.state || error !== this.error) {
      this.state = state;
      this.error = error;
      const d = { op: 'status', conn: this.id, state };
      if (error) d.error = error;
      this.ad.emit(d);
    }
  }

  sleep(ms) { return new Promise((r) => { this.wake = r; this.timer = setTimeout(r, ms); }); }

  start() {
    if (this.task) return;
    this.running = true;
    this.task = this.scan().catch((e) => stderr(`scan ${this.id}: ${e && e.stack ? e.stack : e}`));
  }

  async scan() {
    let k = 0;
    while (this.running) {
      if (!this.opened) {
        try {
          await this.drv.open(this.drv.config);
        } catch (e) {
          if (!this.running) break;
          this.status('offline', errText(e));
          await this.sleep(BACKOFF[Math.min(k, BACKOFF.length - 1)]);
          k += 1;
          continue;
        }
        if (!this.running) {
          try { await this.drv.close(); } catch (_) { /* 忽略 */ }
          break;
        }
        this.opened = true;
        k = 0;
        this.last = new Map();
        this.fullT = -Infinity;
        this.status(this.tripped ? 'degraded' : 'online');
      }
      const rd = dict();
      const periods = [];
      for (const [n, t] of Object.entries(this.tags)) {
        if (!t.readable) continue;
        rd[n] = t;
        if (t.scanMs) periods.push(t.scanMs);
      }
      const per = periods.length ? Math.min(...periods) : parseInt(this.drv.config.poll_ms, 10) || 100;
      const t0 = mono();
      if (Object.keys(rd).length) {
        let got;
        try {
          got = (await this.drv.read(rd)) || {};
        } catch (e) {
          if (!this.running) break;
          this.opened = false;
          this.status('offline', errText(e));
          try { await this.drv.close(); } catch (_) { /* 忽略 */ }
          continue;
        }
        if (!this.running) break;
        this.report(got);
      }
      await this.sleep(Math.max(5, per - (mono() - t0)));
    }
  }

  report(got) {
    const full = mono() - this.fullT >= FULL_EVERY_MS;
    const rows = [];
    for (let [n, v] of entries(got)) {
      const t = this.tags[n];
      if (!t) continue;
      let q = 'good';
      let ts = null;
      if (Array.isArray(v)) {                          // [值, 质量, 设备时间戳]
        [v, q = 'good', ts = null] = v;
        if (!QUALITIES.includes(q)) q = 'bad';
      }
      if (v === undefined) v = null;
      const old = this.last.get(n);
      let changed;
      if (!old || old.q !== q) changed = true;
      else if (t.deadband && isNum(v) && isNum(old.v)) changed = Math.abs(v - old.v) > t.deadband;
      else changed = !same(old.v, v);
      if (changed || full) {
        rows.push([n, v, q, ts ?? null]);
        this.last.set(n, { v, q });
      }
    }
    if (full) this.fullT = mono();
    if (rows.length) this.ad.emit({ op: 'data', conn: this.id, t: nowMs(), values: rows });
  }

  async writeSafe(why) {
    const items = this.safe.filter(([n]) => n in this.tags);
    if (!items.length || !this.opened) return;
    try {
      const res = (await withTimeout(() => this.drv.write(items), 2000)) || {};
      const bad = entries(res).filter(([, e]) => e);
      this.drv.log('warn', `safe state (${why}): ${JSON.stringify(items)}` + (bad.length ? ` errors ${JSON.stringify(Object.fromEntries(bad))}` : ''));
    } catch (e) {
      this.drv.log('error', `safe state (${why}) failed: ${errText(e)}`);
    }
  }

  async stop() {
    this.running = false;
    if (this.timer) { clearTimeout(this.timer); if (this.wake) this.wake(); }
    if (this.task) {
      await withTimeout(() => this.task, 3000).catch(() => {});
      this.task = null;
    }
    if (this.opened) await withTimeout(() => this.drv.close(), 3000).catch(() => {});
    this.opened = false;
  }
}

class Adapter {
  constructor(id, name = '', version = '1.0.0', vendor = '', lang = 'node') {
    Object.assign(this, { id, name: name || id, version, vendor, lang });
    this.drivers = new Map();
    this.conns = new Map();
    this.out = null;
    this.lastRx = mono();
  }

  add(Cls) {
    if (!Cls.type) throw new Error('driver class needs a static type');
    this.drivers.set(Cls.type, Cls);
    return this;
  }

  // ---------------- 发送
  emit(d) {
    if (this.out) this.out(JSON.stringify(d, (k, v) => (typeof v === 'bigint' ? Number(v) : v)));
  }

  hello() {
    return { op: 'hello', protocol: PROTOCOL,
      adapter: { id: this.id, name: this.name, version: this.version, vendor: this.vendor, lang: this.lang, sdk: VERSION },
      drivers: [...this.drivers.values()].map((c) => c.describe()) };
  }

  ack(rid, kw = {}) {
    if (rid !== undefined && rid !== null) this.emit({ op: 'ack', id: rid, ...kw });
  }

  // ---------------- 处理一条消息
  async handle(d) {
    this.lastRx = mono();
    const op = d.op;
    const rid = d.id;
    const cid = String(d.conn || '');
    let c = this.conns.get(cid);
    switch (op) {
      case 'ping':
        return this.emit({ op: 'pong', t: d.t ?? null });
      case 'pong':
        return undefined;
      case 'welcome':
        if (d.rejected && Object.keys(d.rejected).length) stderr(`server rejected drivers: ${JSON.stringify(d.rejected)}`);
        return undefined;
      case 'error':
        return stderr(`server error: ${d.msg}`);
      case 'open': {
        const Cls = this.drivers.get(String(d.driver || ''));
        if (!Cls) return this.ack(rid, { error: `unknown driver ${d.driver}` });
        if (c) await c.stop();
        c = new Conn(this, cid, Cls, d.config);
        this.conns.set(cid, c);
        try {
          await withTimeout(() => c.drv.open(c.drv.config), Number((d.config || {}).timeout_ms) || 5000);
          c.opened = true;
        } catch (e) {
          this.conns.delete(cid);
          return this.ack(rid, { error: errText(e) });
        }
        return this.ack(rid);
      }
      case 'define': {
        if (!c) return this.ack(rid, { error: `connection ${cid} is not open` });
        const tags = (Array.isArray(d.tags) ? d.tags : []).map((t) => new Tag(t || {}));
        const errs = dict();
        for (const t of tags) {
          let e;
          try { e = c.drv.checkAddress(t); } catch (x) { e = errText(x); }
          if (e) errs[t.name] = String(e);
        }
        c.tags = dict();
        for (const t of tags) if (!(t.name in errs)) c.tags[t.name] = t;
        c.drv.tags = Object.assign(dict(), c.tags);
        c.watchdogMs = parseInt(d.watchdog_ms, 10) || 0;
        c.safe = (Array.isArray(d.safe) ? d.safe : []).filter((x) => Array.isArray(x) && x.length >= 2).map((x) => [String(x[0]), x[1]]);
        this.ack(rid, { errors: errs });
        c.status('online');
        return c.start();
      }
      case 'write': {
        const raw = Array.isArray(d.items) ? d.items : [];
        if (!c || !c.opened) return this.ack(rid, { results: raw.map((x) => [x[0], false, 'connection not open']) });
        const items = raw.map((x) => [String(x[0]), x[1]]);
        const res = dict();
        const bad = dict();
        for (const [n] of items) if (!c.tags[n] || !c.tags[n].writable) bad[n] = 'unknown or read-only tag';
        const todo = items.filter(([n]) => !(n in bad));
        if (todo.length) {
          try {
            const got = await withTimeout(() => c.drv.write(todo), Number(d.deadline_ms) || 2000);
            for (const [n, e] of entries(got)) res[n] = e;
          } catch (e) {
            const msg = e instanceof TimeoutError ? 'deadline exceeded' : errText(e);
            for (const [n] of todo) res[n] = msg;
          }
        }
        Object.assign(res, bad);
        return this.ack(rid, { results: items.map(([n]) => [n, !res[n], res[n] ? String(res[n]) : '']) });
      }
      case 'safe_state':
        if (c) await c.writeSafe(d.reason || 'requested');
        return this.ack(rid);
      case 'browse': {
        if (!c) return this.ack(rid, { error: `connection ${cid} is not open` });
        try {
          return this.ack(rid, { items: (await c.drv.browse(String(d.path || ''))) || [] });
        } catch (e) {
          return this.ack(rid, { error: e instanceof NotSupportedError ? 'browse not supported' : errText(e) });
        }
      }
      case 'close':
        if (c) {
          await c.stop();
          this.conns.delete(cid);
        }
        return this.ack(rid);
      default:
        return this.ack(rid, { error: `unknown op ${op}` });   // 没有 id 的不认识消息：ack() 什么也不发
    }
  }

  /** 适配器侧看门狗：主程序超过 watchdog_ms 没消息 → 写安全值、报 degraded；恢复后报 online。另外每秒发一次 ping。 */
  startWatchdog() {
    let lastPing = -Infinity;
    let busy = false;
    return setInterval(async () => {
      if (busy) return;
      busy = true;
      try {
        const now = mono();
        if (now - lastPing >= 1000) {
          lastPing = now;
          this.emit({ op: 'ping', t: nowMs() });
        }
        const quiet = now - this.lastRx;
        for (const c of [...this.conns.values()]) {
          if (!c.watchdogMs) continue;
          if (quiet > c.watchdogMs && !c.tripped) {
            c.tripped = true;
            await c.writeSafe('watchdog');
            c.status('degraded', 'server heartbeat lost, safe values written');
          } else if (quiet <= c.watchdogMs && c.tripped) {
            c.tripped = false;
            c.status(c.opened ? 'online' : 'offline');
          }
        }
      } finally {
        busy = false;
      }
    }, 50);
  }

  async closeAll(why) {
    for (const c of [...this.conns.values()]) {
      await c.writeSafe(why);
      await c.stop();
    }
    this.conns.clear();
  }

  /** recv() → 一条消息（字符串）或 null（对端关了）。 */
  async serve(recv) {
    this.lastRx = mono();
    this.emit(this.hello());                         // hello 必须是第一条，之后才起看门狗（它会发 ping）
    const wd = this.startWatchdog();
    try {
      for (;;) {
        const line = await recv();
        if (line === null) break;
        const s = line.trim();
        if (!s) continue;
        let d;
        try { d = JSON.parse(s); } catch (_) { d = undefined; }
        if (!d || typeof d !== 'object' || Array.isArray(d)) {
          stderr(`bad json: ${s.slice(0, 200)}`);
          continue;
        }
        try {
          await this.handle(d);
        } catch (e) {
          stderr(e && e.stack ? e.stack : String(e));
        }
      }
    } finally {
      clearInterval(wd);
      await this.closeAll('server gone');
    }
  }

  // ---------------- 传输
  async runStdio() {
    const rawWrite = process.stdout.write.bind(process.stdout);
    process.stdout.write = process.stderr.write.bind(process.stderr);   // 用户的 console.log / stdout 输出都转到 stderr
    process.stdout.on('error', () => {});                                // 主程序关了管道：等 stdin EOF 收尾
    this.out = (s) => { rawWrite(s + '\n'); };
    const inbox = new Inbox();
    const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity, terminal: false });
    rl.on('line', (l) => inbox.push(l));
    rl.on('close', () => inbox.push(null));
    await this.serve(() => inbox.next());
    // stdin 关了：安全值已写、连接已关。等 stdout 写完自然退出；驱动留下的定时器之类最多再等 1.5 s。
    setTimeout(() => process.exit(0), 1500).unref();
  }

  async runWs(url, token = '') {
    if (typeof WebSocket !== 'function') throw new Error('WebSocket mode needs Node 22+ (global WebSocket)');
    let k = 0;
    for (;;) {
      try {
        const full = token ? `${url}${url.includes('?') ? '&' : '?'}token=${encodeURIComponent(token)}` : url;
        const ws = new WebSocket(full);
        ws.binaryType = 'arraybuffer';
        const inbox = new Inbox();
        ws.onmessage = (ev) => inbox.push(typeof ev.data === 'string' ? ev.data : Buffer.from(ev.data).toString('utf8'));
        await new Promise((resolve, reject) => {
          ws.onopen = resolve;
          ws.onerror = (ev) => reject(new Error((ev && ev.message) || 'connection failed'));
          ws.onclose = (ev) => reject(new Error(`closed (${ev.code})`));
        });
        k = 0;
        ws.onclose = () => inbox.push(null);
        ws.onerror = () => {};
        this.out = (s) => { if (ws.readyState === WebSocket.OPEN) ws.send(s); };
        stderr(`connected to ${url}`);
        await this.serve(() => inbox.next());
        try { ws.close(); } catch (_) { /* 忽略 */ }
      } catch (e) {
        stderr(`${url}: ${errText(e)}`);
      }
      this.out = null;
      await delay(BACKOFF[Math.min(k, BACKOFF.length - 1)]);
      k += 1;
    }
  }

  run(argv = process.argv.slice(2)) {
    let server = process.env.SDAP_URL || '';
    let token = process.env.SDAP_TOKEN || '';
    for (let i = 0; i < argv.length; i += 1) {
      const eq = argv[i].indexOf('=');
      const key = argv[i].startsWith('--') && eq > 0 ? argv[i].slice(0, eq) : argv[i];
      const val = () => (key !== argv[i] ? argv[i].slice(eq + 1) : argv[++i] || '');
      if (key === '--server') server = val();
      else if (key === '--token') token = val();
      else if (key === '-h' || key === '--help') {
        process.stdout.write(`${this.name} (SimFactory device adapter, ${PROTOCOL})\n`
          + '  --server ws://host:8800/api/adapter/v1   (omit for stdio; env SDAP_URL)\n'
          + '  --token  TOKEN                           (adapter token; env SDAP_TOKEN)\n');
        return;
      } else {
        stderr(`unknown argument ${argv[i]}`);
        process.exit(2);
      }
    }
    process.on('unhandledRejection', (e) => stderr(`unhandled rejection: ${e && e.stack ? e.stack : e}`));
    (server ? this.runWs(server, token) : this.runStdio()).catch((e) => {
      stderr(errText(e));
      process.exit(1);
    });
  }
}

module.exports = { Adapter, Driver, Tag, TimeoutError, NotSupportedError, PROTOCOL, VERSION };
