<!--
Copyright 2026 蜂元科技（郑州）有限责任公司
SPDX-License-Identifier: Apache-2.0
-->
# 模板：HslCommunication（C#）

> **未验证（没有真机 / 厂商授权）**。没有用客户的授权版 HslCommunication 连过真 PLC。地址写法、字符串长度、断线判断都要在现场核对，真机跑通一致性检查后才能交付。

## 用途

有的客户已经买了 HslCommunication（一个覆盖西门子、三菱、欧姆龙、Modbus 等多种 PLC 的商业通信库）。这个模板把它接到 C# SDK 上，PLC 型号由配置 `plc` 选择。模板里示范了 S7-1200/1500、Modbus TCP、三菱 MC 三种，别的型号照着 `switch` 加一个分支就行。

## 库从哪来

HslCommunication 是商业库，**由客户自己购买授权并提供** `HslCommunication.dll`（或他们的 NuGet 授权）。授权码通过配置项 `auth_code` 传进来，只存在客户现场的 SimFactory 配置里。

**DLL 和授权码都不要提交进本仓库**。把 DLL 放进本目录的 `lib\`（`*.dll` 已被 `.gitignore` 忽略）；项目文件里用 `HintPath` 引用它。我们自己的发行包也不能夹带这个 DLL，部署时由客户放到 exe 旁边。

## 怎么填

- `Open`：设授权码，按型号创建设备对象，`ConnectServer()`；失败抛异常，SDK 按 1/2/5/10 s 重连。
- `Read`：按点的类型调 `ReadBool / ReadInt16 / ReadInt32 / ReadFloat / ReadDouble / ReadString`。单个点失败报 `bad`；全部失败时抛异常，SDK 会报 offline 并重连。
- `Write`：按类型调对应的 `Write` 重载，成功返回 `""`，失败返回 `OperateResult.Message`。
- `Close`：`ConnectClose()`。
- 地址写法照 HslCommunication 文档（例如 S7 的 `M0.0`、`DB1.0`，三菱的 `D100`）。

## 编译和运行

```powershell
dotnet build -c Release        # 需要 lib\HslCommunication.dll；输出 bin\Release\net8.0\HslAdapter.dll
dotnet bin\Release\net8.0\HslAdapter.dll --server ws://主机:8800/api/adapter/v1 --token vf_xxx
```

如果客户手上的 DLL 只有 .NET Framework 版，把 `TargetFramework` 改成 `net48`，并照 `csharp/examples/SimFeeder/SimFeeder.csproj` 加上 `Microsoft.NETFramework.ReferenceAssemblies`。

## 一致性检查（需要连着真 PLC 或厂商仿真器）

```powershell
python -m vfactory devio conformance --cmd "dotnet sdk/adapter/templates/hslcommunication-csharp/bin/Release/net8.0/HslAdapter.dll" --config "{\"plc\": \"s7-1200\", \"host\": \"192.168.0.1\", \"auth_code\": \"客户的授权码\"}" --tags "[{\"address\": \"M10.0\", \"dtype\": \"BOOL\", \"access\": \"rw\"}]"
```

写入测试会真的往 PLC 写值，选一个现场确认过的空闲地址。
