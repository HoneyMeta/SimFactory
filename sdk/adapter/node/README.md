<!--
Copyright 2026 蜂元科技（郑州）有限责任公司
SPDX-License-Identifier: Apache-2.0
-->
# SimFactory 适配器 SDK（Node.js）

`simfactory-adapter.js` 一个文件，零依赖，CommonJS。行为和 Python 版一致：hello、应答、按 scan_ms 轮询并只报变化（每 5 s 补一次全量）、写入截止时间、心跳、适配器侧看门狗（主程序没消息就写安全值并报 degraded）、设备断线重连、WebSocket 断开后重新拨入。

- stdio 模式：Node 18 以上。
- WebSocket 模式：Node 22 以上（用 Node 自带的全局 `WebSocket`）。它发不了自定义请求头，所以令牌放在 URL 的 `?token=` 里。

## 写一个驱动

```js
const { Adapter, Driver } = require('./simfactory-adapter');

class MyDriver extends Driver {
  static type = 'my_device';                 // 小写字母、数字、_ . -，全局唯一
  static label = '我的设备';
  static caps = ['read', 'write'];
  static configSchema = { type: 'object', properties: { host: { type: 'string', title: 'IP' } } };
  static tagTemplates = [{ address: 'R1', dtype: 'INT', access: 'r', label: '寄存器 1' }];

  async open(config) { /* 连设备；失败就抛异常，SDK 按 1/2/5/10 s 重试 */ }
  async read(tags) { return { /* 点名: 值，或 点名: [值, 'uncertain', 设备时间戳ms] */ }; }
  async write(items) { return { /* 点名: '' 表示成功，否则写错误说明 */ }; }
  async close() {}
}

new Adapter('my-adapter', '我的适配器', '1.0.0').add(MyDriver).run();
```

可选：`checkAddress(tag)` 返回 `''` 或错误说明；`browse(path)` 返回点列表；`this.log(level, msg)`、`this.trace('tx'|'rx', Buffer或文本, 说明)`。stdio 模式下 `console.log` 会被转到 stderr，放心打日志。

## 运行和自测

```bash
node examples/sim_feeder.js                                   # stdio，由 SimFactory 拉起
node examples/sim_feeder.js --server ws://主机:8800/api/adapter/v1 --token vf_xxx   # 拨入
# 环境变量 SDAP_URL / SDAP_TOKEN 等同于 --server / --token

# 在 SimFactory 源码目录里跑一致性检查
python -m vfactory devio conformance --cmd "node sdk/adapter/node/examples/sim_feeder.js"
python -m vfactory devio conformance --listen 127.0.0.1:9771 --launch "node sdk/adapter/node/examples/sim_feeder.js"
```

许可：Apache-2.0（见上一级目录的 LICENSE）。
