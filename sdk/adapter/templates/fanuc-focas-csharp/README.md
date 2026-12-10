<!--
Copyright 2026 蜂元科技（郑州）有限责任公司
SPDX-License-Identifier: Apache-2.0
-->
# 模板：FANUC FOCAS2（C#，x86）

> **未验证（没有真机 / 厂商授权）**。没有在 FANUC 数控上跑过。空变量的判断、错误码的含义要对照客户手上的 FOCAS2 手册核对，真机跑通一致性检查后才能交付。

## 用途

通过以太网读写 FANUC 数控系统的宏变量（例如 `#500`），用来和 SimFactory 交换节拍、计数、工件号这类数据。用到 4 个函数：

| 函数 | 作用 |
| --- | --- |
| `cnc_allclibhndl3` | 按 IP / 端口（默认 8193）连接，拿库句柄 |
| `cnc_rdmacro` | 读一个宏变量：尾数 + 小数位数 |
| `cnc_wrmacro` | 写一个宏变量 |
| `cnc_freelibhndl` | 释放句柄 |

## FOCAS 库从哪来

FOCAS2 库（`Fwlib32.dll` 以及附带的 `fwlibe1.dll` 等）是 FANUC 的授权软件，**由客户提供**（随机床或向 FANUC 申请）。CNC 那边要开通以太网功能，并在参数里配好 FOCAS 端口。

**不要把 FANUC 的 DLL、头文件或手册提交进本仓库**。把 DLL 放进本目录的 `lib\`（已被 `.gitignore` 的 `*.dll` 忽略），编译时会复制到 exe 旁边。代码里的函数声明是照公开接口自己写的，没有拷 FANUC 的示例代码。

## 怎么填

- `Open`：`cnc_allclibhndl3`，失败抛异常（SDK 会按 1/2/5/10 s 重连）。超时参数单位是秒。
- `Read`：逐个 `cnc_rdmacro`。返回负数一般是通信 / 句柄错误，抛异常让 SDK 重连；正数表示变量号等参数不对，这个点报 `bad`。
- `Write`：`cnc_wrmacro`，值按配置的小数位数换成尾数。
- `Close`：`cnc_freelibhndl`。
- 句柄只在拿到它的线程里用：C# SDK 每条连接一个专用线程，正好满足。

## 编译和运行

```powershell
dotnet build -c Release        # bin\Release\net48\FocasAdapter.exe（32 位）
```

在 SimFactory 的“设备接入 → 适配器”里登记 exe 路径，或者 `FocasAdapter.exe --server ws://主机:8800/api/adapter/v1 --token vf_xxx` 拨入。

## 一致性检查（需要连着真 CNC）

```powershell
python -m vfactory devio conformance --cmd "sdk/adapter/templates/fanuc-focas-csharp/bin/Release/net48/FocasAdapter.exe" --config "{\"host\": \"192.168.1.20\"}" --tags "[{\"address\": \"#500\", \"dtype\": \"REAL\", \"access\": \"rw\"}]"
```

检查会真的往 `#500` 写 1、再写安全值 0。先和现场确认这个变量没被加工程序使用。
