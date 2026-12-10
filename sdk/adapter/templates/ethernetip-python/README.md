<!--
Copyright 2026 蜂元科技（郑州）有限责任公司
SPDX-License-Identifier: Apache-2.0
-->
# 模板：EtherNet/IP（罗克韦尔 Logix，Python）

> **未验证（没有真机 / 厂商授权）**。没有连过 ControlLogix / CompactLogix。pycomm3 返回值的细节（数组、结构体、断线时的表现）要在现场核对，真机跑通一致性检查后才能交付。

## 用途

按标签名读写罗克韦尔 ControlLogix / CompactLogix 的控制器标签（EtherNet/IP + CIP），例如 `Line1_Run`、`Counts[3]`、`Program:Main.Speed`。用的是 Python SDK 和开源库 [pycomm3](https://github.com/ottowayi/pycomm3) 的 `LogixDriver`。

## 库从哪来

pycomm3 是 MIT 许可的开源库，用 `pip install pycomm3` 装到运行适配器的那台机器上。**不要把它（或任何第三方库的副本）拷进本仓库**。PLC 侧不需要额外授权，但要确认控制器允许外部 CIP 连接（有的现场开了防火墙或访问控制）。

## 怎么填

- `open`：`LogixDriver(path).open()`，path 是 `IP` 或 `IP/槽号`。连接失败抛异常，SDK 会按 1/2/5/10 s 重连。
- `read`：一次 `plc.read(*标签名)` 读完全部点；单个标签出错报 `bad`，整体断线抛异常。
- `write`：`plc.write((标签名, 值), ...)`，每个点返回 `''` 或错误说明。
- `close`：`plc.close()`。
- pycomm3 是阻塞调用，模板把它放进每条连接独占的单线程池里执行，不会卡住 SDK 的事件循环，也不会并发访问同一个连接。
- `check_address` 用控制器上传的标签表做了粗检查；结构体成员、程序标签只查顶层名字。

## 运行

```bash
pip install pycomm3
python sdk/adapter/templates/ethernetip-python/ethernetip_adapter.py                       # stdio，由 SimFactory 拉起
python sdk/adapter/templates/ethernetip-python/ethernetip_adapter.py --server ws://主机:8800/api/adapter/v1 --token vf_xxx
```

## 一致性检查（需要连着真控制器）

```bash
python -m vfactory devio conformance --cmd "python sdk/adapter/templates/ethernetip-python/ethernetip_adapter.py" \
    --config '{"path": "192.168.1.10/0"}' \
    --tags '[{"address": "SF_Test_Bool", "dtype": "BOOL", "access": "rw"}, {"address": "SF_Test_Dint", "dtype": "DINT", "access": "r"}]'
```

写入测试会真的改控制器里的标签，先在 PLC 程序里建专用的测试标签（上面例子里的 `SF_Test_*`）。
