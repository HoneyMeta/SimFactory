// Copyright 2026 蜂元科技（郑州）有限责任公司
// SPDX-License-Identifier: Apache-2.0
//
// 模板，未验证（没有真机 / 厂商授权）：FANUC 数控系统宏变量读写（FOCAS2 以太网，Fwlib32.dll），C# SDK。
// Fwlib32.dll 由客户提供（FANUC 的 FOCAS2 库，需授权），放在 exe 旁边，不进仓库。下面的声明按 FOCAS2 文档的接口自己写的，以手册为准。

using System;
using System.Collections.Generic;
using System.Globalization;
using System.Runtime.InteropServices;
using System.Text.Json.Nodes;
using SimFactory.Adapter;

namespace FocasAdapter
{
    internal static class Focas
    {
        private const string Dll = "Fwlib32.dll";                   // 32 位；附带的 fwlibe1.dll 等也要放在一起

        /// <summary>宏变量：编号、（保留）、尾数、小数位数。值 = Value / 10^Decimals。</summary>
        [StructLayout(LayoutKind.Sequential)]
        public struct Odbm
        {
            public short Number;
            public short Dummy;
            public int Value;                                         // Win32 的 long = 32 位
            public short Decimals;
        }

        public const short MacroLength = 10;                          // 手册规定的数据块长度

        [DllImport(Dll, CharSet = CharSet.Ansi)]
        public static extern short cnc_allclibhndl3(string ip, ushort port, int timeoutSeconds, out ushort handle);

        [DllImport(Dll)]
        public static extern short cnc_freelibhndl(ushort handle);

        [DllImport(Dll)]
        public static extern short cnc_rdmacro(ushort handle, short number, short length, out Odbm macro);

        [DllImport(Dll)]
        public static extern short cnc_wrmacro(ushort handle, short number, short length, int value, short decimals);
    }

    internal sealed class FocasDriver : Driver
    {
        public override string Type => "fanuc_focas";
        public override string Label => "FANUC 数控（FOCAS2 宏变量）";
        public override JsonObject ConfigSchema => new JsonObject
        {
            ["type"] = "object",
            ["required"] = new JsonArray("host"),
            ["properties"] = new JsonObject
            {
                ["host"] = new JsonObject { ["type"] = "string", ["title"] = "CNC 的 IP" },
                ["port"] = new JsonObject { ["type"] = "integer", ["title"] = "FOCAS 端口", ["default"] = 8193 },
                ["timeout_s"] = new JsonObject { ["type"] = "integer", ["title"] = "超时 (s)", ["default"] = 10 },
                ["decimals"] = new JsonObject { ["type"] = "integer", ["title"] = "写入时的小数位数", ["default"] = 3 },
            },
        };
        public override string AddressHelp => "宏变量号，如 #500、#100";
        public override IEnumerable<TagTemplate> TagTemplates => new[]
        {
            new TagTemplate("#500", "REAL", "rw", "公共变量 #500"),
            new TagTemplate("#501", "REAL", "r", "公共变量 #501"),
        };

        private ushort handle;
        private bool connected;

        // 都在这条连接自己的线程上调用：FOCAS 句柄只在一个线程里用。
        public override void Open(IDictionary<string, object> config)
        {
            short rc = Focas.cnc_allclibhndl3(CfgString("host"), (ushort)CfgInt("port", 8193), CfgInt("timeout_s", 10), out handle);
            if (rc != 0) throw new InvalidOperationException($"cnc_allclibhndl3 failed: EW {rc}");
            connected = true;
        }

        public override string CheckAddress(Tag tag) => Number(tag.Address) > 0 ? "" : $"bad macro variable {tag.Address} (use #number, e.g. #500)";

        public override IDictionary<string, object> Read(IReadOnlyDictionary<string, Tag> tags)
        {
            var result = new Dictionary<string, object>();
            foreach (var kv in tags)
            {
                short rc = Focas.cnc_rdmacro(handle, Number(kv.Value.Address), Focas.MacroLength, out var m);
                if (rc < 0) throw new InvalidOperationException($"cnc_rdmacro: EW {rc}");          // 负数多为通信 / 句柄错误：断开重连
                if (rc != 0) result[kv.Key] = new Reading(null, "bad");                              // 正数：这个变量号不对等
                else if (m.Decimals < 0) result[kv.Key] = new Reading(null, "uncertain");            // 空变量（<空>），按手册核对
                else result[kv.Key] = m.Value / Math.Pow(10, m.Decimals);
            }
            return result;
        }

        public override IDictionary<string, string> Write(IReadOnlyList<(string Tag, object Value)> items)
        {
            short dec = (short)CfgInt("decimals", 3);
            var result = new Dictionary<string, string>();
            foreach (var (tag, value) in items)
            {
                double v = value is bool b ? (b ? 1 : 0) : Convert.ToDouble(value ?? 0, CultureInfo.InvariantCulture);
                double scaled = Math.Round(v * Math.Pow(10, dec));
                if (Math.Abs(scaled) > int.MaxValue) { result[tag] = "value out of range"; continue; }
                short rc = Focas.cnc_wrmacro(handle, Number(Tags[tag].Address), Focas.MacroLength, (int)scaled, dec);
                result[tag] = rc == 0 ? "" : $"cnc_wrmacro: EW {rc}";
            }
            return result;
        }

        public override void Close()
        {
            if (!connected) return;
            Focas.cnc_freelibhndl(handle);
            connected = false;
        }

        private static short Number(string address)
        {
            string s = (address ?? "").Trim().TrimStart('#');
            return short.TryParse(s, NumberStyles.None, CultureInfo.InvariantCulture, out var n) && n > 0 ? n : (short)0;
        }
    }

    internal static class Program
    {
        private static int Main(string[] args) => new Adapter("fanuc-focas", "FANUC FOCAS 适配器", "0.1.0").Add<FocasDriver>().Run(args);
    }
}
