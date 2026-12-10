<!--
Copyright 2026 蜂元科技（郑州）有限责任公司
SPDX-License-Identifier: Apache-2.0
-->
# SimFactory 设备适配器 SDK

## 适配器是什么

适配器是一个独立的小程序：一头用厂商 SDK、私有协议或任何第三方库连设备，另一头按 **SDAP v1**（SimFactory Device Adapter Protocol）和 SimFactory 交换 JSON 消息。SimFactory 内置驱动覆盖不到的设备（厂商 DLL、数控、机器人、数据库等），都可以写一个适配器接进来。

两种连法：

- **stdio**：SimFactory 按“设备接入 → 适配器”里登记的命令行拉起适配器，stdin / stdout 每行一个 JSON（stdout 只走协议，日志写 stderr）。
- **WebSocket**：适配器自己拨入 `ws://主机:8800/api/adapter/v1`，带令牌（范围 adapter），可以跑在另一台机器上，例如车间里装着厂商软件的那台工控机。

协议说明见 `docs/adapter-protocol.md`。驱动只需要实现 open / read / write / close 四个方法。握手、应答、轮询和变化上报、写入截止时间、心跳、看门狗（主程序失联时写安全值）、断线重连都由 SDK 负责。

## 四种语言

| 语言 | 位置 | 传输 | 验证情况 |
| --- | --- | --- | --- |
| Python | `python/simfactory_adapter.py` | stdio + WebSocket | 参考实现；一致性检查全部通过（B 机，Windows） |
| Node.js | `node/` | stdio + WebSocket（Node 22+ 自带 WebSocket，令牌走 `?token=`） | 一致性检查全部通过（B 机：stdio 和 WebSocket） |
| C# | `csharp/` | stdio + WebSocket（`Authorization` 头） | 一致性检查全部通过（B 机：net8.0 的 stdio 和 WebSocket，net48 x86 的 stdio） |
| C++ | `cpp/` | 只有 stdio | macOS clang 编译通过，stdio 冒烟测试和一致性检查通过；Windows / MSVC 和 CMake 构建尚未验证 |

每种语言都带一个“模拟供料站”示例（`sim_feeder`），不连真设备，行为一致，可以对照着写自己的驱动。另外：

- `examples/sim-bench/`：Python 版模拟供料站。
- `examples/sqlite/`：Python 示例，把 SQLite 表里的单元格当点（地址 `表.列@rowid`）。
- `templates/`：几种常见设备的骨架（厂商 32 位 DLL、FANUC FOCAS、HslCommunication、EtherNet/IP、KUKA），**都没有在真机上验证过**，用之前先看各自的 README。

## 一致性检查

在 SimFactory 源码目录里运行，检查程序扮演主程序，逐项验证 SDAP v1（hello、ping/pong、open、define、数据上报、写入、看门狗、safe_state、未知消息、browse、close、stdin 关闭后退出）：

```bash
# stdio：拉起适配器
python -m vfactory devio conformance --cmd "python sdk/adapter/examples/sim-bench/sim_feeder_adapter.py"
python -m vfactory devio conformance --cmd "node sdk/adapter/node/examples/sim_feeder.js"

# WebSocket：等适配器拨入（--launch 会设置 SDAP_URL / SDAP_TOKEN 再拉起它）
python -m vfactory devio conformance --listen 127.0.0.1:9771 --launch "node sdk/adapter/node/examples/sim_feeder.js"

# 真设备：给出 open 的配置和要测的点
python -m vfactory devio conformance --cmd "..." --config '{"host": "192.168.1.10"}' --tags '[{"address": "D100", "dtype": "INT", "access": "rw"}]'
```

不给 `--tags` 时用驱动自己声明的 tag_templates，不给 `--config` 时用 config_schema 里的默认值。有 FAIL 时退出码为 1；WARN 是建议项。写入测试会真的往设备写值（先写 1 / true，看门狗测试再写安全值 0 / false），连真机时要选安全的测试地址。

## 许可

本目录（SDK、示例、模板）按 **Apache-2.0** 发布，见 `LICENSE`。可以把 SDK 文件直接拷进自己的工程，闭源、商用都行，按 Apache-2.0 保留版权和许可声明即可。

SimFactory 主程序是 AGPL。**只通过 SDAP 协议（stdio 或 WebSocket）和 SimFactory 通信的适配器，不受 AGPL 约束**，具体条款见仓库根目录的 `ADDITIONAL-PERMISSION.md`。

## 厂商 SDK 不进本仓库

厂商的 DLL、SDK、头文件、手册和授权码（FANUC FOCAS、HslCommunication、各家 PLC / 机器人的开发包等）一律由客户提供，**永远不提交进本仓库**，也不放进我们的发行包。`.gitignore` 已经忽略了 `*.dll`、`*.lib`；模板里约定把这些文件放在各自目录的 `lib\` 下，只留在本机。
