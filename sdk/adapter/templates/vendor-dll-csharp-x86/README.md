<!--
Copyright 2026 蜂元科技（郑州）有限责任公司
SPDX-License-Identifier: Apache-2.0
-->
# 模板：厂商 32 位 DLL（C#，x86）

> **未验证（没有真机 / 厂商授权）**。这是骨架，没有连过真设备。`Native` 里的函数名和返回码是示意，照厂商手册改完、用真机跑通一致性检查之后才能交付。

## 用途

很多设备只给一个 Windows 32 位 DLL（加一个 .h 头文件）。这个模板用 P/Invoke 调它，再用 C# SDK 接到 SimFactory。项目按 net48 + x86 编译，因为 32 位 DLL 只能在 32 位进程里加载。

## 厂商 DLL 从哪来

由客户（或设备厂商）提供，通常在设备附带的 SDK 光盘或厂商网站的开发包里。把 DLL 放进本目录的 `lib\`，编译时会复制到 exe 旁边。

**厂商 DLL、头文件、手册一律不提交进本仓库**：`sdk/adapter/.gitignore` 已经忽略了 `*.dll`，`lib\` 也不要 `git add`。授权归客户，我们只交付自己写的代码。

## 怎么填

1. `Native`：照头文件逐个写 `[DllImport]`。注意调用约定（`WINAPI` 就是 StdCall）、字符串编码（多数是 ANSI）、`long` 在 Win32 下是 32 位（C# 用 `int`）。
2. `Open`：建立连接、拿句柄；失败就抛异常，SDK 会报 offline 并按 1/2/5/10 s 重连。
3. `Read`：逐点读。整条连接断了就抛异常；只是某个点读不到，返回 `new Reading(null, "bad")`。
4. `Write`：逐点写，成功返回 `""`，失败返回错误说明。
5. `Close`：释放句柄。
6. 改 `Type`、`Label`、`ConfigSchema`、`TagTemplates`，以及 `Program` 里的适配器 id。

这些方法都在每条连接自己的线程上调用，同一个句柄不会被并发使用。

## 编译和运行

```powershell
dotnet build -c Release        # 输出 bin\Release\net48\VendorDllAdapter.exe（32 位）
```

在 SimFactory 的“设备接入 → 适配器”里登记这个 exe 的路径（stdio 模式），或者让它拨入：

```powershell
VendorDllAdapter.exe --server ws://主机:8800/api/adapter/v1 --token vf_xxx
```

## 一致性检查（需要连着真机或厂商模拟器）

```powershell
python -m vfactory devio conformance --cmd "sdk/adapter/templates/vendor-dll-csharp-x86/bin/Release/net48/VendorDllAdapter.exe" --config "{\"host\": \"192.168.1.10\"}" --tags "[{\"address\": \"D100\", \"dtype\": \"REAL\", \"access\": \"rw\"}]"
```

全部 PASS 再上线。写入测试会真的往设备写值，所以要选一个安全的测试地址。
