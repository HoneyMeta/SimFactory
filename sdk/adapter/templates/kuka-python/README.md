<!--
Copyright 2026 蜂元科技（郑州）有限责任公司
SPDX-License-Identifier: Apache-2.0
-->
# 模板：KUKA 机器人（KUKAVARPROXY，Python）

> **未验证（没有真机 / 厂商授权）**。没有连过 KUKA 控制柜。报文格式按公开资料自己实现，应答末尾状态字节的含义尤其需要在真机上核对；真机跑通一致性检查后才能交付。

## 用途

读写 KUKA KRC4 / KRC5 控制柜里的 KRL 全局变量（`$OV_PRO`、`$IN[1]`、`$OUT[5]`、`$config.dat` 里声明的自定义变量等），让 SimFactory 和机器人交换握手信号、计数、状态。用的是 Python SDK，只靠标准库的 TCP。

## 机器人侧的软件从哪来

KUKAVARPROXY 是装在机器人控制柜 Windows 侧的一个小服务（社区工具，监听 TCP 7000）。是否允许安装、装哪个版本，**由客户和机器人集成商决定并负责安装**；它和 KUKA 官方的选件（如 EthernetKRL、OPC UA）不是一回事，正式项目优先问客户有没有官方接口的授权。

**不要把 KUKAVARPROXY 或 KUKA 的任何软件、手册提交进本仓库**。本模板只包含我们自己写的客户端代码。

## 怎么填

- `open`：TCP 连控制柜的 7000 端口；连不上抛异常，SDK 按 1/2/5/10 s 重连。
- `read`：逐个变量发读请求，把 KRL 文本按点的类型转换（`TRUE`/`FALSE`、整数、实数；结构体原样给文本）。网络错误直接抛，变量名不对报 `bad`。
- `write`：把值格式化成 KRL 文本发写请求。写 `$OUT[n]` 之类会直接动机器人的 I/O，务必和现场确认。
- `close`：关 socket。
- 报文都通过 `trace` 发给 SimFactory 的报文查看器，调试时能看到原始字节。

## 运行

```bash
python sdk/adapter/templates/kuka-python/kuka_adapter.py                                   # stdio，由 SimFactory 拉起
python sdk/adapter/templates/kuka-python/kuka_adapter.py --server ws://主机:8800/api/adapter/v1 --token vf_xxx
```

## 一致性检查（需要连着真控制柜，或 OfficeLite 等仿真环境）

```bash
python -m vfactory devio conformance --cmd "python sdk/adapter/templates/kuka-python/kuka_adapter.py" \
    --config '{"host": "172.31.1.147"}' \
    --tags '[{"address": "SF_TEST_FLAG", "dtype": "BOOL", "access": "rw"}, {"address": "$OV_PRO", "dtype": "INT", "access": "r"}]'
```

写入测试会真的改变量。先在 `$config.dat` 里声明一个专用的测试变量（例如 `SF_TEST_FLAG`），不要拿 `$OUT[...]` 做测试。
