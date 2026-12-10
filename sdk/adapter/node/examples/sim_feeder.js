// Copyright 2026 蜂元科技（郑州）有限责任公司
// SPDX-License-Identifier: Apache-2.0
/*
 * sim-bench（Node 版）：纯软件的"模拟供料站"适配器，和 Python 版 examples/sim-bench/sim_feeder_adapter.py 行为一致。
 * 不连任何真实设备，演示、CI 和对照着写自己的适配器用。
 *
 * 供料站：料仓（magazine 件）、推料气缸（PUSH 伸出，0.8 s 到位；松开 0.6 s 缩回）、两个磁性开关（EXTENDED / RETRACTED）、
 * 出料位光电（PART_AT_END）、料仓空（MAG_EMPTY）、计数（COUNT）、指示灯（LAMP）。取走出料位的件：写 TAKE 上升沿。
 * 料仓空 refill_s 秒后自动补满。
 *
 *   node sim_feeder.js                                                         # stdio（SimFactory 拉起）
 *   node sim_feeder.js --server ws://127.0.0.1:8800/api/adapter/v1 --token vf_xxx
 */
'use strict';

const { Adapter, Driver } = require('../simfactory-adapter');

const POINTS = { // 地址 → [类型, 读写, 说明]
  PUSH: ['BOOL', 'w', '推料气缸伸出'],
  LAMP: ['BOOL', 'w', '指示灯'],
  TAKE: ['BOOL', 'w', '取走出料位的件（上升沿）'],
  EXTENDED: ['BOOL', 'r', '气缸伸出到位'],
  RETRACTED: ['BOOL', 'r', '气缸缩回到位'],
  PART_AT_END: ['BOOL', 'r', '出料位有件'],
  MAG_EMPTY: ['BOOL', 'r', '料仓空'],
  MAG_COUNT: ['INT', 'r', '料仓件数'],
  COUNT: ['DINT', 'r', '累计推出件数'],
  LAMP_FB: ['BOOL', 'r', '指示灯反馈'],
};

const seconds = () => performance.now() / 1000;

/** 供料站的物理模型（20 ms 一步）。 */
class Feeder {
  constructor(magazine = 8, speed = 1.0, refillS = 10.0) {
    this.cap = magazine;
    this.speed = speed;
    this.refillS = refillS;
    this.mag = magazine;
    this.x = 0.0;                      // 气缸行程 0 = 缩回，1 = 伸出
    this.cmd = { PUSH: false, LAMP: false, TAKE: false };
    this.atEnd = false;
    this.count = 0;
    this.pushedThisStroke = false;
    this.emptySince = null;
    this.prevTake = false;
  }

  step(dt) {
    dt *= this.speed;
    if (this.cmd.PUSH) {
      this.x = Math.min(1.0, this.x + dt / 0.8);
    } else {
      this.x = Math.max(0.0, this.x - dt / 0.6);
      if (this.x <= 0.0) this.pushedThisStroke = false;
    }
    if (this.x >= 1.0 && !this.pushedThisStroke && this.mag > 0 && !this.atEnd) {
      this.mag -= 1;
      this.atEnd = true;
      this.count += 1;
      this.pushedThisStroke = true;
    }
    const take = this.cmd.TAKE;
    if (take && !this.prevTake) this.atEnd = false;
    this.prevTake = take;
    if (this.mag === 0) {
      if (this.emptySince === null) this.emptySince = seconds();
      if (seconds() - this.emptySince >= this.refillS) {
        this.mag = this.cap;
        this.emptySince = null;
      }
    } else {
      this.emptySince = null;
    }
  }

  values() {
    return { EXTENDED: this.x >= 1.0, RETRACTED: this.x <= 0.0, PART_AT_END: this.atEnd, MAG_EMPTY: this.mag === 0,
      MAG_COUNT: this.mag, COUNT: this.count, LAMP_FB: this.cmd.LAMP, PUSH: this.cmd.PUSH, LAMP: this.cmd.LAMP, TAKE: this.cmd.TAKE };
  }
}

class SimFeeder extends Driver {
  static type = 'sim_feeder';
  static label = '模拟供料站（sim-bench，纯软件）';
  static caps = ['read', 'write', 'browse', 'trace'];
  static configSchema = { type: 'object', properties: {
    magazine: { type: 'integer', title: '料仓容量', default: 8, minimum: 1 },
    speed: { type: 'number', title: '动作快慢倍数', default: 1.0 },
    refill_s: { type: 'number', title: '料仓空后自动补料 (s)', default: 10.0 },
    fail_open: { type: 'boolean', title: '模拟连不上（测试用）', default: false } } };
  static addressHelp = '点名即地址：' + Object.keys(POINTS).join('、');
  static tagTemplates = Object.entries(POINTS).map(([address, [dtype, access, label]]) => ({ address, dtype, access, label }));

  async open(config) {
    if (config.fail_open) {
      const e = new Error('simulated: device not reachable');
      e.name = 'ConnectionError';
      throw e;
    }
    this.m = new Feeder(parseInt(config.magazine, 10) || 8, Number(config.speed) || 1.0, Number(config.refill_s) || 10.0);
    let last = seconds();
    this.timer = setInterval(() => {
      const now = seconds();
      this.m.step(now - last);
      last = now;
    }, 20);
  }

  checkAddress(tag) {
    const a = tag.address.trim().toUpperCase();
    if (!(a in POINTS)) return `unknown address ${tag.address} (use one of ${Object.keys(POINTS).join(', ')})`;
    if (tag.access.includes('w') && !POINTS[a][1].includes('w')) return `${a} is read-only`;
    return '';
  }

  async read(tags) {
    const v = this.m.values();
    const out = {};
    for (const [n, t] of Object.entries(tags)) out[n] = v[t.address.trim().toUpperCase()] ?? null;
    return out;
  }

  async write(items) {
    const out = {};
    for (const [n, val] of items) {
      const a = this.tags[n].address.trim().toUpperCase();
      this.m.cmd[a] = Boolean(val);
      this.trace('tx', Buffer.from(`${a}=${val ? 1 : 0}`), `write ${a} = ${Boolean(val)}`);
      out[n] = '';
    }
    return out;
  }

  async browse(path) { // eslint-disable-line no-unused-vars
    return Object.entries(POINTS).map(([address, [dtype, access, label]]) => ({ address, dtype, access, label }));
  }

  async close() {
    if (this.timer) clearInterval(this.timer);
    this.timer = null;
  }
}

if (require.main === module) {
  new Adapter('sim-bench-node', 'SimFactory 模拟实训台适配器（Node）', '1.0.0', 'SimFactory').add(SimFeeder).run();
}

module.exports = { SimFeeder, Feeder, POINTS };
