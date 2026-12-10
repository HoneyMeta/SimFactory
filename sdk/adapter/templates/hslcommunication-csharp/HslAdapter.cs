// Copyright 2026 蜂元科技（郑州）有限责任公司
// SPDX-License-Identifier: Apache-2.0
//
// 模板，未验证（没有真机 / 厂商授权）：用 HslCommunication（商业库，客户自己购买授权并提供 DLL）读写 PLC，C# SDK。
// 这里只示范西门子 S7、Modbus TCP、三菱 MC 三种，其它型号照着 switch 加。HslCommunication.dll 不进仓库。

using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text.Json.Nodes;
using HslCommunication;
using HslCommunication.Core;
using HslCommunication.ModBus;
using HslCommunication.Profinet.Melsec;
using HslCommunication.Profinet.Siemens;
using SimFactory.Adapter;

namespace HslAdapter
{
    internal sealed class HslDriver : Driver
    {
        public override string Type => "hsl_plc";
        public override string Label => "PLC（HslCommunication）";
        public override JsonObject ConfigSchema => new JsonObject
        {
            ["type"] = "object",
            ["required"] = new JsonArray("plc", "host"),
            ["properties"] = new JsonObject
            {
                ["plc"] = new JsonObject { ["type"] = "string", ["title"] = "型号", ["enum"] = new JsonArray("s7-1200", "s7-1500", "modbus-tcp", "melsec-mc"), ["default"] = "s7-1200" },
                ["host"] = new JsonObject { ["type"] = "string", ["title"] = "IP 地址" },
                ["port"] = new JsonObject { ["type"] = "integer", ["title"] = "端口（0 = 默认）", ["default"] = 0 },
                ["station"] = new JsonObject { ["type"] = "integer", ["title"] = "Modbus 站号", ["default"] = 1 },
                ["auth_code"] = new JsonObject { ["type"] = "string", ["title"] = "HslCommunication 授权码（客户的）", ["default"] = "" },
            },
        };
        public override string AddressHelp => "按 HslCommunication 的地址写法，如 S7：M0.0、DB1.0；Modbus：100；三菱：D100、M10";
        public override IEnumerable<TagTemplate> TagTemplates => new[] { new TagTemplate("M0.0", "BOOL", "rw", "示例位"), new TagTemplate("DB1.0", "REAL", "r", "示例实数") };

        private IReadWriteNet dev;
        private Func<OperateResult> connect;
        private Action disconnect;

        public override void Open(IDictionary<string, object> config)
        {
            string code = CfgString("auth_code");
            if (code.Length > 0 && !Authorization.SetAuthorizationCode(code)) throw new InvalidOperationException("HslCommunication auth code rejected");
            string host = CfgString("host");
            int port = CfgInt("port", 0);
            switch (CfgString("plc", "s7-1200"))
            {
                case "s7-1200":
                case "s7-1500":
                {
                    var s7 = new SiemensS7Net(CfgString("plc") == "s7-1500" ? SiemensPLCS.S1500 : SiemensPLCS.S1200, host);
                    if (port > 0) s7.Port = port;
                    dev = s7; connect = () => s7.ConnectServer(); disconnect = () => s7.ConnectClose();
                    break;
                }
                case "modbus-tcp":
                {
                    var mb = new ModbusTcpNet(host, port > 0 ? port : 502, (byte)CfgInt("station", 1));
                    dev = mb; connect = () => mb.ConnectServer(); disconnect = () => mb.ConnectClose();
                    break;
                }
                case "melsec-mc":
                {
                    var mc = new MelsecMcNet(host, port > 0 ? port : 6000);
                    dev = mc; connect = () => mc.ConnectServer(); disconnect = () => mc.ConnectClose();
                    break;
                }
                default:
                    throw new ArgumentException("unknown plc " + CfgString("plc"));
            }
            var r = connect();
            if (!r.IsSuccess) throw new IOException(r.Message);
        }

        public override IDictionary<string, object> Read(IReadOnlyDictionary<string, Tag> tags)
        {
            var result = new Dictionary<string, object>();
            string firstError = null;
            foreach (var kv in tags)
            {
                string a = kv.Value.Address;
                (bool ok, object v, string msg) = kv.Value.Dtype switch
                {
                    "BOOL" => Get(dev.ReadBool(a)),
                    "INT" => Get(dev.ReadInt16(a)),
                    "DINT" => Get(dev.ReadInt32(a)),
                    "REAL" => Get(dev.ReadFloat(a)),
                    "LREAL" => Get(dev.ReadDouble(a)),
                    "STRING" => Get(dev.ReadString(a, 32)),          // TODO 字符串长度按实际改
                    _ => (false, null, "unsupported dtype " + kv.Value.Dtype),
                };
                result[kv.Key] = ok ? v : new Reading(null, "bad");
                if (!ok) firstError ??= msg;
            }
            if (firstError != null && AllBad(result.Values))
                throw new IOException(firstError);                   // 一个都读不到：多半断线了，交给 SDK 重连
            return result;
        }

        public override IDictionary<string, string> Write(IReadOnlyList<(string Tag, object Value)> items)
        {
            var result = new Dictionary<string, string>();
            foreach (var (tag, value) in items)
            {
                string a = Tags[tag].Address;
                var c = CultureInfo.InvariantCulture;
                OperateResult r = Tags[tag].Dtype switch
                {
                    "BOOL" => dev.Write(a, ToBool(value)),
                    "INT" => dev.Write(a, Convert.ToInt16(value, c)),
                    "DINT" => dev.Write(a, Convert.ToInt32(value, c)),
                    "REAL" => dev.Write(a, Convert.ToSingle(value, c)),
                    "LREAL" => dev.Write(a, Convert.ToDouble(value, c)),
                    "STRING" => dev.Write(a, Convert.ToString(value, c) ?? ""),
                    _ => new OperateResult("unsupported dtype " + Tags[tag].Dtype),
                };
                result[tag] = r.IsSuccess ? "" : r.Message;
            }
            return result;
        }

        public override void Close() => disconnect?.Invoke();

        private static (bool, object, string) Get<T>(OperateResult<T> r) => (r.IsSuccess, r.Content, r.Message);

        private static bool AllBad(IEnumerable<object> values)
        {
            foreach (var v in values) if (!(v is Reading)) return false;
            return true;
        }
    }

    internal static class Program
    {
        private static int Main(string[] args) => new Adapter("hsl-plc", "HslCommunication PLC 适配器", "0.1.0").Add<HslDriver>().Run(args);
    }
}
