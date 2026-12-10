<!--
Copyright 2026 蜂元科技（郑州）有限责任公司
SPDX-License-Identifier: Apache-2.0
-->
# SimFactory 适配器 SDK（C#）

- `SimFactory.Adapter/`：SDK 库，netstandard2.0，.NET Framework 4.6.1+ 和 .NET 6/8 都能引用。唯一依赖是 System.Text.Json（NuGet）。
- `examples/SimFeeder/`：模拟供料站示例（和 Python 版 sim_feeder 行为一致），同时编 `net8.0` 和 `net48`（x86）。

SDK 做的事和 Python 版一样：hello、应答、按 scan_ms 轮询并只报变化（每 5 s 补一次全量）、写入截止时间、心跳、适配器侧看门狗（主程序没消息就写安全值并报 degraded）、设备断线重连、WebSocket 断开后重新拨入。支持 stdio 和 WebSocket（`ClientWebSocket`，令牌放在 `Authorization: Bearer` 头里）。

## 写一个驱动

```csharp
using SimFactory.Adapter;

class MyDriver : Driver
{
    public override string Type => "my_device";
    public override void Open(IDictionary<string, object> config) { /* 连设备；失败抛异常，SDK 按 1/2/5/10 s 重试 */ }
    public override IDictionary<string, object> Read(IReadOnlyDictionary<string, Tag> tags) { /* {点名: 值} 或 new Reading(值, "bad") */ }
    public override IDictionary<string, string> Write(IReadOnlyList<(string Tag, object Value)> items) { /* {点名: "" 或错误说明} */ }
    public override void Close() { }
}

static int Main(string[] args) => new Adapter("my-adapter", "我的适配器", "1.0.0").Add<MyDriver>().Run(args);
```

驱动的方法是同步的。SDK 给每条连接开一个专用线程，所有驱动方法都在这个线程上调用：同一连接不会并发，句柄也只在一个线程里用（很多厂商 DLL 要求这样）。写入截止时间、open 的 `timeout_ms` 由 SDK 负责。配置用 `CfgString / CfgInt / CfgDouble / CfgBool` 取；日志和报文用 `Log(level, msg)`、`Trace("tx", bytes, 说明)`。stdio 模式下 `Console.WriteLine` 会被转到 stderr。

## 编译

需要 .NET SDK 8（6 也行）。不用装 .NET Framework 4.8 目标包，项目引用了 `Microsoft.NETFramework.ReferenceAssemblies`。

```powershell
cd sdk/adapter/csharp/examples/SimFeeder
dotnet build -c Release
# bin/Release/net8.0/SimFeeder.dll    —— 64 位 / 任意 CPU，dotnet 运行
# bin/Release/net48/SimFeeder.exe     —— 32 位（x86），.NET Framework 4.8
```

**net48 x86 这一份是给厂商 32 位 DLL 用的**：很多设备厂商只提供 32 位的 Windows DLL，它只能被 32 位进程加载。要包这种 DLL，就照 SimFeeder 的项目文件，用 net48 + `PlatformTarget` x86（见 `../templates/vendor-dll-csharp-x86/`）。

## 接到 SimFactory

- stdio：在 SimFactory 的“设备接入 → 适配器”里登记命令行，例如 `dotnet D:\adapters\SimFeeder.dll` 或 `D:\adapters\SimFeeder.exe`，由 SimFactory 拉起。
- WebSocket（适配器可以在另一台机器上）：
  ```powershell
  SimFeeder.exe --server ws://主机:8800/api/adapter/v1 --token vf_xxx
  ```
  环境变量 `SDAP_URL` / `SDAP_TOKEN` 等同于这两个参数。令牌在 SimFactory 里创建，范围选 adapter。

## 一致性检查

在 SimFactory 源码目录里：

```powershell
python -m vfactory devio conformance --cmd "dotnet sdk/adapter/csharp/examples/SimFeeder/bin/Release/net8.0/SimFeeder.dll"
python -m vfactory devio conformance --cmd "sdk/adapter/csharp/examples/SimFeeder/bin/Release/net48/SimFeeder.exe"
python -m vfactory devio conformance --listen 127.0.0.1:9771 --launch "dotnet sdk/adapter/csharp/examples/SimFeeder/bin/Release/net8.0/SimFeeder.dll"
```

许可：Apache-2.0（见上一级目录的 LICENSE）。
