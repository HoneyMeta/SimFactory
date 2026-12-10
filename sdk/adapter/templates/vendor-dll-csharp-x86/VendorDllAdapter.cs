// Copyright 2026 蜂元科技（郑州）有限责任公司
// SPDX-License-Identifier: Apache-2.0
//
// 模板，未验证（没有真机 / 厂商授权）：用 P/Invoke 包一层厂商的 32 位 DLL，做成 SimFactory 适配器（C# SDK）。
// Native 里的函数名、参数、返回码只是“常见的样子”，请照厂商的头文件（.h）和手册改。厂商 DLL 不要提交进仓库。

using System;
using System.Collections.Generic;
using System.Globalization;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json.Nodes;
using SimFactory.Adapter;

namespace VendorDllAdapter
{
    /// <summary>厂商 DLL 的导出函数（示意）。头文件里写了 WINAPI / __stdcall 就用 StdCall，什么都没写一般是 Cdecl。</summary>
    internal static class Native
    {
        private const string Dll = "VendorApi.dll";                 // TODO 厂商 DLL 的文件名；放在 exe 旁边
        private const CallingConvention Cc = CallingConvention.StdCall;

        [DllImport(Dll, CallingConvention = Cc, CharSet = CharSet.Ansi)]
        public static extern int Vendor_Open(string host, int port, int timeoutMs, out IntPtr handle);

        [DllImport(Dll, CallingConvention = Cc)]
        public static extern int Vendor_Close(IntPtr handle);

        [DllImport(Dll, CallingConvention = Cc, CharSet = CharSet.Ansi)]
        public static extern int Vendor_ReadValue(IntPtr handle, string address, out double value);

        [DllImport(Dll, CallingConvention = Cc, CharSet = CharSet.Ansi)]
        public static extern int Vendor_WriteValue(IntPtr handle, string address, double value);

        [DllImport(Dll, CallingConvention = Cc, CharSet = CharSet.Ansi)]
        public static extern int Vendor_ErrorText(int code, StringBuilder buffer, int size);
    }

    internal sealed class VendorDriver : Driver
    {
        public override string Type => "vendor_x";                    // TODO 驱动类型：小写字母、数字、_ . -
        public override string Label => "厂商 X 控制器（DLL）";
        public override JsonObject ConfigSchema => new JsonObject
        {
            ["type"] = "object",
            ["required"] = new JsonArray("host"),
            ["properties"] = new JsonObject
            {
                ["host"] = new JsonObject { ["type"] = "string", ["title"] = "IP 地址" },
                ["port"] = new JsonObject { ["type"] = "integer", ["title"] = "端口", ["default"] = 5000 },
                ["timeout_ms"] = new JsonObject { ["type"] = "integer", ["title"] = "超时 (ms)", ["default"] = 3000 },
            },
        };
        public override string AddressHelp => "厂商的变量地址，例如 D100、M10";
        public override IEnumerable<TagTemplate> TagTemplates => new[] { new TagTemplate("D100", "REAL", "r", "示例寄存器") };

        private IntPtr handle = IntPtr.Zero;

        // 这些方法都在“这条连接自己的线程”上调用：句柄只在一个线程里用，不会并发。
        public override void Open(IDictionary<string, object> config)
        {
            if (IntPtr.Size != 4) throw new PlatformNotSupportedException("the vendor DLL is 32-bit: run the net48 x86 build");
            Check(Native.Vendor_Open(CfgString("host"), CfgInt("port", 5000), CfgInt("timeout_ms", 3000), out handle), "open");
        }

        public override IDictionary<string, object> Read(IReadOnlyDictionary<string, Tag> tags)
        {
            var result = new Dictionary<string, object>();
            foreach (var kv in tags)
            {
                int rc = Native.Vendor_ReadValue(handle, kv.Value.Address, out double v);
                if (rc == 0) result[kv.Key] = FromDevice(kv.Value.Dtype, v);
                else if (IsLinkError(rc)) throw new InvalidOperationException("read: " + ErrorText(rc));   // 抛出去：SDK 报 offline 并重连
                else result[kv.Key] = new Reading(null, "bad");                                         // 只是这个点读不到
            }
            return result;
        }

        public override IDictionary<string, string> Write(IReadOnlyList<(string Tag, object Value)> items)
        {
            var result = new Dictionary<string, string>();
            foreach (var (tag, value) in items)
            {
                double v = value is bool b ? (b ? 1 : 0) : Convert.ToDouble(value ?? 0, CultureInfo.InvariantCulture);
                int rc = Native.Vendor_WriteValue(handle, Tags[tag].Address, v);
                result[tag] = rc == 0 ? "" : ErrorText(rc);
            }
            return result;
        }

        public override void Close()
        {
            if (handle == IntPtr.Zero) return;
            Native.Vendor_Close(handle);
            handle = IntPtr.Zero;
        }

        private static object FromDevice(string dtype, double v) => dtype switch
        {
            "BOOL" => v != 0,
            "SINT" or "INT" or "DINT" or "LINT" => (long)Math.Round(v),
            _ => v,
        };

        private static bool IsLinkError(int rc) => rc < 0;           // TODO 按手册：哪些返回码表示“连接断了”

        private static string ErrorText(int rc)
        {
            var sb = new StringBuilder(256);
            return Native.Vendor_ErrorText(rc, sb, sb.Capacity) == 0 ? $"{sb} (rc={rc})" : $"rc={rc}";
        }

        private static void Check(int rc, string what)
        {
            if (rc != 0) throw new InvalidOperationException($"{what} failed: {ErrorText(rc)}");
        }
    }

    internal static class Program
    {
        private static int Main(string[] args) => new Adapter("vendor-x", "厂商 X 适配器", "0.1.0").Add<VendorDriver>().Run(args);
    }
}
