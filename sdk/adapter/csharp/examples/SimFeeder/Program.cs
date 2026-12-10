// Copyright 2026 蜂元科技（郑州）有限责任公司
// SPDX-License-Identifier: Apache-2.0
//
// sim-bench（C# 版）：纯软件的“模拟供料站”适配器，和 Python 版 examples/sim-bench/sim_feeder_adapter.py 行为一致。
// 不连任何真实设备，演示、CI 和对照着写自己的适配器用。
//
// 供料站：料仓（magazine 件）、推料气缸（PUSH 伸出，0.8 s 到位；松开 0.6 s 缩回）、两个磁性开关（EXTENDED / RETRACTED）、
// 出料位光电（PART_AT_END）、料仓空（MAG_EMPTY）、计数（COUNT）、指示灯（LAMP）。取走出料位的件：写 TAKE 上升沿。
// 料仓空 refill_s 秒后自动补满。
//
//     SimFeeder.exe                                                        stdio（SimFactory 拉起）
//     SimFeeder.exe --server ws://127.0.0.1:8800/api/adapter/v1 --token vf_xxx

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.Json.Nodes;
using System.Threading;
using SimFactory.Adapter;

namespace SimFeederExample
{
    internal static class Points
    {
        // 地址, 类型, 读写, 说明
        public static readonly (string Address, string Dtype, string Access, string Label)[] All =
        {
            ("PUSH", "BOOL", "w", "推料气缸伸出"),
            ("LAMP", "BOOL", "w", "指示灯"),
            ("TAKE", "BOOL", "w", "取走出料位的件（上升沿）"),
            ("EXTENDED", "BOOL", "r", "气缸伸出到位"),
            ("RETRACTED", "BOOL", "r", "气缸缩回到位"),
            ("PART_AT_END", "BOOL", "r", "出料位有件"),
            ("MAG_EMPTY", "BOOL", "r", "料仓空"),
            ("MAG_COUNT", "INT", "r", "料仓件数"),
            ("COUNT", "DINT", "r", "累计推出件数"),
            ("LAMP_FB", "BOOL", "r", "指示灯反馈"),
        };

        public static readonly Dictionary<string, string> Access = All.ToDictionary(p => p.Address, p => p.Access);
    }

    /// <summary>供料站的物理模型（20 ms 一步）。</summary>
    internal sealed class Feeder
    {
        static readonly Stopwatch Clock = Stopwatch.StartNew();
        readonly int cap;
        readonly double speed, refillS;
        int mag, count;
        double x;                                   // 气缸行程 0 = 缩回，1 = 伸出
        bool atEnd, pushedThisStroke, prevTake;
        double? emptySince;
        public readonly Dictionary<string, bool> Cmd = new Dictionary<string, bool> { ["PUSH"] = false, ["LAMP"] = false, ["TAKE"] = false };

        public Feeder(int magazine, double speed, double refillS)
        {
            cap = magazine; mag = magazine; this.speed = speed; this.refillS = refillS;
        }

        public void Step(double dt)
        {
            dt *= speed;
            if (Cmd["PUSH"])
            {
                x = Math.Min(1.0, x + dt / 0.8);
            }
            else
            {
                x = Math.Max(0.0, x - dt / 0.6);
                if (x <= 0.0) pushedThisStroke = false;
            }
            if (x >= 1.0 && !pushedThisStroke && mag > 0 && !atEnd)
            {
                mag--; atEnd = true; count++; pushedThisStroke = true;
            }
            bool take = Cmd["TAKE"];
            if (take && !prevTake) atEnd = false;
            prevTake = take;
            if (mag == 0)
            {
                double now = Clock.Elapsed.TotalSeconds;
                emptySince ??= now;
                if (now - emptySince.Value >= refillS) { mag = cap; emptySince = null; }
            }
            else
            {
                emptySince = null;
            }
        }

        public Dictionary<string, object> Values() => new Dictionary<string, object>
        {
            ["EXTENDED"] = x >= 1.0, ["RETRACTED"] = x <= 0.0, ["PART_AT_END"] = atEnd, ["MAG_EMPTY"] = mag == 0,
            ["MAG_COUNT"] = mag, ["COUNT"] = count, ["LAMP_FB"] = Cmd["LAMP"], ["PUSH"] = Cmd["PUSH"], ["LAMP"] = Cmd["LAMP"], ["TAKE"] = Cmd["TAKE"],
        };
    }

    internal sealed class SimFeeder : Driver
    {
        public override string Type => "sim_feeder";
        public override string Label => "模拟供料站（sim-bench，纯软件）";
        public override string[] Caps => new[] { "read", "write", "browse", "trace" };
        public override JsonObject ConfigSchema => new JsonObject
        {
            ["type"] = "object",
            ["properties"] = new JsonObject
            {
                ["magazine"] = new JsonObject { ["type"] = "integer", ["title"] = "料仓容量", ["default"] = 8, ["minimum"] = 1 },
                ["speed"] = new JsonObject { ["type"] = "number", ["title"] = "动作快慢倍数", ["default"] = 1.0 },
                ["refill_s"] = new JsonObject { ["type"] = "number", ["title"] = "料仓空后自动补料 (s)", ["default"] = 10.0 },
                ["fail_open"] = new JsonObject { ["type"] = "boolean", ["title"] = "模拟连不上（测试用）", ["default"] = false },
            },
        };
        public override string AddressHelp => "点名即地址：" + string.Join("、", Points.All.Select(p => p.Address));
        public override IEnumerable<TagTemplate> TagTemplates => Points.All.Select(p => new TagTemplate(p.Address, p.Dtype, p.Access, p.Label));

        readonly object mu = new object();
        Feeder m;
        Thread th;
        volatile bool running;

        public override void Open(IDictionary<string, object> config)
        {
            if (CfgBool("fail_open")) throw new IOException("simulated: device not reachable");
            m = new Feeder(CfgInt("magazine", 8), CfgDouble("speed", 1.0), CfgDouble("refill_s", 10.0));
            running = true;
            th = new Thread(() =>
            {
                var sw = Stopwatch.StartNew();
                double last = 0;
                while (running)
                {
                    Thread.Sleep(20);
                    double now = sw.Elapsed.TotalSeconds;
                    lock (mu) m.Step(now - last);
                    last = now;
                }
            }) { IsBackground = true, Name = "sim-feeder" };
            th.Start();
        }

        public override string CheckAddress(Tag tag)
        {
            string a = tag.Address.Trim().ToUpperInvariant();
            if (!Points.Access.TryGetValue(a, out var acc))
                return $"unknown address {tag.Address} (use one of {string.Join(", ", Points.All.Select(p => p.Address))})";
            if (tag.Writable && !acc.Contains("w")) return $"{a} is read-only";
            return "";
        }

        public override IDictionary<string, object> Read(IReadOnlyDictionary<string, Tag> tags)
        {
            Dictionary<string, object> v;
            lock (mu) v = m.Values();
            var result = new Dictionary<string, object>();
            foreach (var kv in tags)
            {
                v.TryGetValue(kv.Value.Address.Trim().ToUpperInvariant(), out var val);
                result[kv.Key] = val;
            }
            return result;
        }

        public override IDictionary<string, string> Write(IReadOnlyList<(string Tag, object Value)> items)
        {
            var result = new Dictionary<string, string>();
            foreach (var (tag, value) in items)
            {
                string a = Tags[tag].Address.Trim().ToUpperInvariant();
                bool b = ToBool(value);
                lock (mu) m.Cmd[a] = b;
                Trace("tx", Encoding.ASCII.GetBytes($"{a}={(b ? 1 : 0)}"), $"write {a} = {b}");
                result[tag] = "";
            }
            return result;
        }

        public override IEnumerable<object> Browse(string path) =>
            Points.All.Select(p => (object)new TagTemplate(p.Address, p.Dtype, p.Access, p.Label));

        public override void Close()
        {
            running = false;
            th?.Join(500);
        }
    }

    internal static class Program
    {
        private static int Main(string[] args) =>
            new Adapter("sim-bench-csharp", "SimFactory 模拟实训台适配器（C#）", "1.0.0", "SimFactory").Add<SimFeeder>().Run(args);
    }
}
