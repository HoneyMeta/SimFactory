// Copyright 2026 蜂元科技（郑州）有限责任公司
// SPDX-License-Identifier: Apache-2.0
//
// SimFactory 设备适配器 SDK（C#，SDAP v1）。行为和 Python 版 simfactory_adapter.py 一致，协议说明见 docs/adapter-protocol.md。
//
// 写一个驱动：继承 Driver，覆盖 Type / Open / Read / Write / Close（按需 CheckAddress、Browse），然后
//     static int Main(string[] args) => new Adapter("my-adapter", "我的适配器", "1.0.0").Add<MyDriver>().Run(args);
//
// 驱动的方法都是同步的，SDK 在“这条连接自己的线程”上调用它们：同一连接的方法不会并发，
// 句柄只在一个线程里用（很多厂商 DLL 要求这样，例如 FOCAS）。超时由 SDK 处理（写入截止时间、open 的 timeout_ms）。
//
// 运行：
//     MyAdapter.exe                                                    stdio：由 SimFactory 拉起
//     MyAdapter.exe --server ws://主机:8800/api/adapter/v1 --token vf_xxx  WebSocket：适配器拨入（Authorization: Bearer）
//     环境变量 SDAP_URL / SDAP_TOKEN 等同于 --server / --token。stdio 模式下 Console.WriteLine 会被转到 stderr。

using System;
using System.Collections;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Net.WebSockets;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Threading;
using System.Threading.Tasks;

namespace SimFactory.Adapter
{
    /// <summary>一个点：Name 点名，Address 地址，Dtype 类型（BOOL / INT / DINT / REAL / STRING …），Access r / w / rw。</summary>
    public sealed class Tag
    {
        public string Name { get; }
        public string Address { get; }
        public string Dtype { get; }
        public string Access { get; }
        public int ScanMs { get; }
        public double Deadband { get; }
        public bool Readable => Access.Contains("r");
        public bool Writable => Access.Contains("w");

        internal Tag(JsonObject d)
        {
            Name = J.Str(d["tag"]) is { Length: > 0 } n ? n : J.Str(d["name"]);
            Address = J.Str(d["address"]);
            Dtype = (J.Str(d["dtype"]) is { Length: > 0 } t ? t : "BOOL").ToUpperInvariant();
            Access = J.Str(d["access"]) is { Length: > 0 } a ? a : "r";
            ScanMs = (int)J.Num(d["scan_ms"], 0);
            Deadband = J.Num(d["deadband"], 0);
        }

        public override string ToString() => $"Tag({Name}={Address}:{Dtype}/{Access})";
    }

    /// <summary>hello 里给用户的点模板（建点时一键带出）。</summary>
    public sealed class TagTemplate
    {
        public string Address { get; }
        public string Dtype { get; }
        public string Access { get; }
        public string Label { get; }

        public TagTemplate(string address, string dtype, string access, string label = "")
        {
            Address = address; Dtype = dtype; Access = access; Label = label ?? "";
        }

        internal JsonObject ToJson() => new JsonObject { ["address"] = Address, ["dtype"] = Dtype, ["access"] = Access, ["label"] = Label };
    }

    /// <summary>带质量 / 设备时间戳的读数：Read 里返回 new Reading(值, "uncertain", 时间戳ms)。</summary>
    public sealed class Reading
    {
        public object Value { get; }
        public string Quality { get; }
        public long? Ts { get; }

        public Reading(object value, string quality = "good", long? ts = null)
        {
            Value = value; Quality = quality; Ts = ts;
        }
    }

    /// <summary>驱动基类：一个对象 = 一条连接。</summary>
    public abstract class Driver
    {
        public abstract string Type { get; }
        public virtual string Label => Type;
        public virtual string[] Caps => new[] { "read", "write" };
        public virtual JsonObject ConfigSchema => new JsonObject { ["type"] = "object", ["properties"] = new JsonObject() };
        public virtual string AddressHelp => "";
        public virtual IEnumerable<TagTemplate> TagTemplates => Enumerable.Empty<TagTemplate>();

        public string ConnId { get; internal set; } = "";
        public Adapter Adapter { get; internal set; }
        public IDictionary<string, object> Config { get; internal set; } = new Dictionary<string, object>();
        public IReadOnlyDictionary<string, Tag> Tags { get; internal set; } = new Dictionary<string, Tag>();

        // ---- 子类实现（都在这条连接自己的线程上调用）
        /// <summary>连设备；失败抛异常（会按 1 / 2 / 5 / 10 s 重试）。</summary>
        public virtual void Open(IDictionary<string, object> config) { }
        /// <summary>返回 {点名: 值} 或 {点名: new Reading(值, 质量, 时间戳)}。</summary>
        public virtual IDictionary<string, object> Read(IReadOnlyDictionary<string, Tag> tags) => new Dictionary<string, object>();
        /// <summary>返回 {点名: ""（成功）或错误说明}。</summary>
        public virtual IDictionary<string, string> Write(IReadOnlyList<(string Tag, object Value)> items)
        {
            var r = new Dictionary<string, string>();
            foreach (var it in items) r[it.Tag] = "not supported";
            return r;
        }
        public virtual void Close() { }
        /// <summary>"" = 地址合法，否则返回错误说明（define 时逐点调用，只做格式检查，别碰设备）。</summary>
        public virtual string CheckAddress(Tag tag) => string.IsNullOrWhiteSpace(tag.Address) ? "empty address" : "";
        /// <summary>浏览设备里的点；不支持就别覆盖。</summary>
        public virtual IEnumerable<object> Browse(string path) => throw new NotSupportedException("browse not supported");

        // ---- 给子类用的小工具
        public void Log(string level, string msg) =>
            Adapter?.Emit(new JsonObject { ["op"] = "log", ["level"] = level, ["msg"] = msg ?? "", ["conn"] = ConnId });

        /// <summary>原始报文给 SimFactory 的报文查看器（可选）：dir "tx" / "rx"。</summary>
        public void Trace(string dir, byte[] data, string text = "")
        {
            var hex = new StringBuilder(data.Length * 2);
            foreach (var b in data) hex.Append(b.ToString("x2"));
            Adapter?.Emit(new JsonObject { ["op"] = "trace", ["conn"] = ConnId, ["dir"] = dir, ["t"] = Adapter.NowMs(), ["text"] = text ?? "", ["hex"] = hex.ToString() });
        }

        public void Trace(string dir, string text) =>
            Adapter?.Emit(new JsonObject { ["op"] = "trace", ["conn"] = ConnId, ["dir"] = dir, ["t"] = Adapter.NowMs(), ["text"] = text ?? "" });

        protected internal string CfgString(string key, string def = "") =>
            Config.TryGetValue(key, out var v) && v != null && !(v is string s && s.Length == 0) ? Convert.ToString(v, CultureInfo.InvariantCulture) : def;
        protected internal double CfgDouble(string key, double def = 0) => J.ToDouble(Config.TryGetValue(key, out var v) ? v : null, def);
        protected internal int CfgInt(string key, int def = 0) => (int)J.ToDouble(Config.TryGetValue(key, out var v) ? v : null, def);
        protected internal bool CfgBool(string key, bool def = false) => Config.TryGetValue(key, out var v) && v != null ? ToBool(v) : def;

        /// <summary>和 Python 的 bool(x) 一样：0、""、null、false 为假。</summary>
        public static bool ToBool(object v) => v switch
        {
            null => false,
            bool b => b,
            string s => s.Length > 0,
            _ => !J.IsNum(v) || J.ToDouble(v, 0) != 0,
        };

        internal JsonObject Describe()
        {
            var caps = new JsonArray();
            foreach (var c in Caps) caps.Add(JsonValue.Create(c));
            var tt = new JsonArray();
            foreach (var t in TagTemplates ?? Enumerable.Empty<TagTemplate>()) tt.Add(t.ToJson());
            return new JsonObject
            {
                ["type"] = Type, ["label"] = string.IsNullOrEmpty(Label) ? Type : Label, ["caps"] = caps,
                ["config_schema"] = ConfigSchema?.DeepClone() ?? new JsonObject { ["type"] = "object" },
                ["address_help"] = AddressHelp ?? "", ["tag_templates"] = tt,
            };
        }
    }

    /// <summary>SDK 自己的超时（和驱动抛的 TimeoutException 区分开）。</summary>
    internal sealed class DeadlineException : TimeoutException
    {
        public DeadlineException(int ms) : base($"timed out after {ms} ms") { }
    }

    /// <summary>JSON 小工具。</summary>
    internal static class J
    {
        static readonly JsonSerializerOptions Opts = new JsonSerializerOptions { Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping };

        public static string Dump(JsonNode n) => n.ToJsonString(Opts);

        public static bool IsNum(object v) => v is byte || v is sbyte || v is short || v is ushort || v is int || v is uint
                                              || v is long || v is ulong || v is float || v is double || v is decimal;

        public static double ToDouble(object v, double def)
        {
            try
            {
                if (v == null || v is string s && s.Length == 0) return def;
                double d = v is bool b ? (b ? 1 : 0) : Convert.ToDouble(v, CultureInfo.InvariantCulture);
                return double.IsNaN(d) ? def : d;
            }
            catch (Exception) { return def; }
        }

        /// <summary>Python 的 str(d.get(k) or '')。</summary>
        public static string Str(JsonNode n)
        {
            if (n == null) return "";
            if (n is JsonValue v && v.TryGetValue(out string s)) return s;
            var o = FromNode(n);
            return o is bool b ? (b ? "True" : "") : o is double || o is long ? (ToDouble(o, 0) == 0 ? "" : Convert.ToString(o, CultureInfo.InvariantCulture)) : Dump(n);
        }

        /// <summary>Python 的 float(d.get(k) or 默认值)。</summary>
        public static double Num(JsonNode n, double def)
        {
            double d = ToDouble(FromNode(n), def);
            return d == 0 ? def : d;
        }

        public static JsonNode Clone(JsonNode n) => n?.DeepClone();

        /// <summary>.NET 值 → JSON。</summary>
        public static JsonNode ToNode(object v)
        {
            switch (v)
            {
                case null: return null;
                case JsonNode n: return n.DeepClone();
                case string s: return JsonValue.Create(s);
                case bool b: return JsonValue.Create(b);
                case char ch: return JsonValue.Create(ch.ToString());
                case Enum e: return JsonValue.Create(e.ToString());
                case float or double: { double d = Convert.ToDouble(v, CultureInfo.InvariantCulture); return double.IsNaN(d) || double.IsInfinity(d) ? null : JsonValue.Create(d); }
                case decimal m: return JsonValue.Create(m);
                case ulong u: return JsonValue.Create(u);
                case byte or sbyte or short or ushort or int or uint or long: return JsonValue.Create(Convert.ToInt64(v, CultureInfo.InvariantCulture));
                case DateTime dt: return JsonValue.Create(dt.ToString("o", CultureInfo.InvariantCulture));
                case TagTemplate t: return t.ToJson();
                case IDictionary dict:
                {
                    var o = new JsonObject();
                    foreach (DictionaryEntry kv in dict) o[Convert.ToString(kv.Key, CultureInfo.InvariantCulture)] = ToNode(kv.Value);
                    return o;
                }
                case IEnumerable seq:
                {
                    var a = new JsonArray();
                    foreach (var x in seq) a.Add(ToNode(x));
                    return a;
                }
                default: return JsonValue.Create(Convert.ToString(v, CultureInfo.InvariantCulture));
            }
        }

        /// <summary>JSON → .NET 值：bool / long / double / string / List&lt;object&gt; / Dictionary&lt;string, object&gt; / null。</summary>
        public static object FromNode(JsonNode n)
        {
            switch (n)
            {
                case null: return null;
                case JsonObject o:
                {
                    var d = new Dictionary<string, object>();
                    foreach (var kv in o) d[kv.Key] = FromNode(kv.Value);
                    return d;
                }
                case JsonArray a: return a.Select(FromNode).ToList();
                case JsonValue v:
                    if (v.TryGetValue(out JsonElement e))
                    {
                        switch (e.ValueKind)
                        {
                            case JsonValueKind.True: return true;
                            case JsonValueKind.False: return false;
                            case JsonValueKind.String: return e.GetString();
                            case JsonValueKind.Number: return e.TryGetInt64(out var l) ? l : (object)e.GetDouble();
                            default: return null;
                        }
                    }
                    if (v.TryGetValue(out bool b)) return b;
                    if (v.TryGetValue(out long l2)) return l2;
                    if (v.TryGetValue(out double d2)) return d2;
                    if (v.TryGetValue(out string s)) return s;
                    return FromNode(JsonNode.Parse(v.ToJsonString()));
            }
            return null;
        }
    }

    /// <summary>一条打开的连接：驱动实例 + 专用线程 + 扫描循环 + 看门狗状态。</summary>
    internal sealed class Conn
    {
        static readonly int[] Backoff = { 1000, 2000, 5000, 10000 };
        static readonly string[] Qualities = { "good", "uncertain", "bad", "stale" };
        const int FullEveryMs = 5000;

        readonly Adapter ad;
        readonly BlockingCollection<Action> jobs = new BlockingCollection<Action>();
        readonly Dictionary<string, (object V, string Q)> last = new Dictionary<string, (object V, string Q)>();
        readonly object stLock = new object();
        long fullT = long.MinValue;
        string state = "", error = "";
        CancellationTokenSource cts;
        Task task;

        public readonly string Id;
        public readonly Driver Drv;
        public volatile Dictionary<string, Tag> Tags = new Dictionary<string, Tag>();
        public volatile List<(string Tag, object Value)> Safe = new List<(string Tag, object Value)>();
        public volatile bool Opened, Tripped;
        public volatile int WatchdogMs;

        public Conn(Adapter ad, string id, Driver drv)
        {
            this.ad = ad; Id = id; Drv = drv;
            var th = new Thread(() => { foreach (var job in jobs.GetConsumingEnumerable()) job(); }) { IsBackground = true, Name = "sdap-conn-" + id };
            th.Start();
        }

        /// <summary>在这条连接自己的线程上执行（驱动方法从不并发）。</summary>
        public Task<T> Run<T>(Func<T> f)
        {
            var tcs = new TaskCompletionSource<T>(TaskCreationOptions.RunContinuationsAsynchronously);
            try { jobs.Add(() => { try { tcs.SetResult(f()); } catch (Exception e) { tcs.SetException(e); } }); }
            catch (InvalidOperationException) { tcs.SetException(new ObjectDisposedException("connection " + Id)); }
            return tcs.Task;
        }

        public Task Do(Action a) => Run(() => { a(); return true; });

        public static async Task<T> WithTimeout<T>(Task<T> t, int ms, CancellationToken ct = default)
        {
            if (t != await Task.WhenAny(t, Task.Delay(ms, ct)).ConfigureAwait(false))
            {
                ct.ThrowIfCancellationRequested();
                throw new DeadlineException(ms);
            }
            return await t.ConfigureAwait(false);
        }

        public static Task WithTimeout(Task t, int ms, CancellationToken ct = default) =>
            WithTimeout(t.ContinueWith(x => { x.GetAwaiter().GetResult(); return true; }, TaskScheduler.Default), ms, ct);

        public void Status(string st, string err = "")
        {
            lock (stLock)
            {
                if (st == state && err == error) return;
                state = st; error = err;
                var d = new JsonObject { ["op"] = "status", ["conn"] = Id, ["state"] = st };
                if (err.Length > 0) d["error"] = err;
                ad.Emit(d);
            }
        }

        public void Start()
        {
            if (task != null) return;
            cts = new CancellationTokenSource();
            var ct = cts.Token;
            task = Task.Run(() => Scan(ct));
        }

        async Task Scan(CancellationToken ct)
        {
            int k = 0;
            try
            {
                while (!ct.IsCancellationRequested)
                {
                    if (!Opened)
                    {
                        try
                        {
                            await WithTimeout(Do(() => Drv.Open(Drv.Config)), Timeout.Infinite, ct);
                        }
                        catch (Exception e) when (!ct.IsCancellationRequested)
                        {
                            Status("offline", Adapter.ErrText(e));
                            await Task.Delay(Backoff[Math.Min(k, Backoff.Length - 1)], ct);
                            k++;
                            continue;
                        }
                        Opened = true; k = 0;
                        last.Clear(); fullT = long.MinValue;
                        Status(Tripped ? "degraded" : "online");
                    }
                    var tags = Tags;
                    var rd = tags.Values.Where(t => t.Readable).ToDictionary(t => t.Name);
                    var periods = rd.Values.Where(t => t.ScanMs > 0).Select(t => t.ScanMs).ToList();
                    int per = periods.Count > 0 ? periods.Min() : Drv.CfgInt("poll_ms", 100);
                    var sw = Stopwatch.StartNew();
                    if (rd.Count > 0)
                    {
                        IDictionary<string, object> got;
                        try
                        {
                            got = await WithTimeout(Run(() => Drv.Read(rd)), Timeout.Infinite, ct);
                        }
                        catch (Exception e) when (!ct.IsCancellationRequested)
                        {
                            Opened = false;
                            Status("offline", Adapter.ErrText(e));
                            try { await WithTimeout(Do(() => Drv.Close()), 3000); } catch (Exception) { }
                            continue;
                        }
                        Report(got ?? new Dictionary<string, object>(), tags);
                    }
                    await Task.Delay((int)Math.Max(5, per - sw.ElapsedMilliseconds), ct);
                }
            }
            catch (OperationCanceledException) { }
            catch (Exception e) { Console.Error.WriteLine($"[sdap] scan {Id}: {e}"); }
        }

        void Report(IDictionary<string, object> got, Dictionary<string, Tag> tags)
        {
            long now = Adapter.Clock;
            bool full = fullT == long.MinValue || now - fullT >= FullEveryMs;
            var rows = new JsonArray();
            foreach (var kv in got)
            {
                if (!tags.TryGetValue(kv.Key, out var t)) continue;
                object v = kv.Value;
                string q = "good";
                long? ts = null;
                if (v is Reading r)
                {
                    v = r.Value; ts = r.Ts;
                    q = Array.IndexOf(Qualities, r.Quality) >= 0 ? r.Quality : "bad";
                }
                bool changed;
                if (!last.TryGetValue(kv.Key, out var old) || old.Q != q) changed = true;
                else if (t.Deadband > 0 && J.IsNum(v) && J.IsNum(old.V)) changed = Math.Abs(J.ToDouble(v, 0) - J.ToDouble(old.V, 0)) > t.Deadband;
                else changed = !(Equals(old.V, v) || J.IsNum(v) && J.IsNum(old.V) && J.ToDouble(v, 0) == J.ToDouble(old.V, 0));
                if (changed || full)
                {
                    rows.Add(new JsonArray(JsonValue.Create(kv.Key), J.ToNode(v), JsonValue.Create(q), ts.HasValue ? JsonValue.Create(ts.Value) : null));
                    last[kv.Key] = (v, q);
                }
            }
            if (full) fullT = now;
            if (rows.Count > 0) ad.Emit(new JsonObject { ["op"] = "data", ["conn"] = Id, ["t"] = Adapter.NowMs(), ["values"] = rows });
        }

        public async Task WriteSafe(string why)
        {
            var tags = Tags;
            var items = Safe.Where(x => tags.ContainsKey(x.Tag)).ToList();
            if (items.Count == 0 || !Opened) return;
            string Fmt(IEnumerable<string> xs) => "[" + string.Join(", ", xs) + "]";
            try
            {
                var res = await WithTimeout(Run(() => Drv.Write(items)), 2000) ?? new Dictionary<string, string>();
                var bad = res.Where(x => !string.IsNullOrEmpty(x.Value)).Select(x => $"{x.Key}: {x.Value}").ToList();
                Drv.Log("warn", $"safe state ({why}): {Fmt(items.Select(x => $"{x.Tag}={x.Value}"))}" + (bad.Count > 0 ? $" errors {Fmt(bad)}" : ""));
            }
            catch (Exception e)
            {
                Drv.Log("error", $"safe state ({why}) failed: {e.Message}");
            }
        }

        public async Task Stop()
        {
            cts?.Cancel();
            if (task != null)
            {
                try { await WithTimeout(task, 3000); } catch (Exception) { }
                task = null;
            }
            if (Opened)
            {
                try { await WithTimeout(Do(() => Drv.Close()), 3000); } catch (Exception) { }
            }
            Opened = false;
            Abandon();
        }

        /// <summary>不再用这条连接：线程做完手上的活就退出。</summary>
        public void Abandon()
        {
            try { jobs.CompleteAdding(); } catch (ObjectDisposedException) { }
        }
    }

    public class Adapter
    {
        public const string Protocol = "sdap/1";
        public const string SdkVersion = "1.0.0";
        static readonly int[] Backoff = { 1000, 2000, 5000, 10000 };
        static readonly Stopwatch Mono = Stopwatch.StartNew();

        public string Id { get; }
        public string Name { get; }
        public string Version { get; }
        public string Vendor { get; }
        public string Lang { get; }

        readonly Dictionary<string, Func<Driver>> factories = new Dictionary<string, Func<Driver>>();
        readonly Dictionary<string, Driver> protos = new Dictionary<string, Driver>();
        readonly ConcurrentDictionary<string, Conn> conns = new ConcurrentDictionary<string, Conn>();
        readonly object outLock = new object();
        volatile Action<string> output;
        long lastRx;

        internal static long Clock => Mono.ElapsedMilliseconds;
        public static long NowMs() => DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
        internal static string ErrText(Exception e) => $"{e.GetType().Name}: {e.Message}";

        public Adapter(string id, string name = "", string version = "1.0.0", string vendor = "", string lang = "csharp")
        {
            Id = id; Name = string.IsNullOrEmpty(name) ? id : name; Version = version; Vendor = vendor ?? ""; Lang = lang;
        }

        public Adapter Add<T>() where T : Driver, new()
        {
            var proto = new T();
            if (string.IsNullOrEmpty(proto.Type)) throw new ArgumentException("driver needs a Type");
            factories[proto.Type] = () => new T();
            protos[proto.Type] = proto;
            return this;
        }

        // ---------------- 发送
        public void Emit(JsonObject d) => output?.Invoke(J.Dump(d));

        JsonObject Hello()
        {
            var drivers = new JsonArray();
            foreach (var p in protos.Values) drivers.Add(p.Describe());
            return new JsonObject
            {
                ["op"] = "hello", ["protocol"] = Protocol,
                ["adapter"] = new JsonObject { ["id"] = Id, ["name"] = Name, ["version"] = Version, ["vendor"] = Vendor, ["lang"] = Lang, ["sdk"] = SdkVersion },
                ["drivers"] = drivers,
            };
        }

        void Ack(JsonNode rid, string key = null, JsonNode val = null)
        {
            if (rid == null) return;
            var d = new JsonObject { ["op"] = "ack", ["id"] = J.Clone(rid) };
            if (key != null) d[key] = val;
            Emit(d);
        }

        // ---------------- 处理一条消息
        async Task Handle(JsonObject d)
        {
            Interlocked.Exchange(ref lastRx, Clock);
            string op = J.Str(d["op"]);
            JsonNode rid = d["id"];
            string cid = J.Str(d["conn"]);
            conns.TryGetValue(cid, out var c);
            switch (op)
            {
                case "ping":
                    Emit(new JsonObject { ["op"] = "pong", ["t"] = J.Clone(d["t"]) });
                    break;
                case "pong":
                    break;
                case "welcome":
                    if (d["rejected"] is JsonObject rj && rj.Count > 0) Console.Error.WriteLine($"[sdap] server rejected drivers: {J.Dump(rj)}");
                    break;
                case "error":
                    Console.Error.WriteLine($"[sdap] server error: {J.Str(d["msg"])}");
                    break;
                case "open":
                {
                    string type = J.Str(d["driver"]);
                    if (!factories.TryGetValue(type, out var make)) { Ack(rid, "error", $"unknown driver {type}"); break; }
                    if (c != null) await c.Stop();
                    var cfg = d["config"] as JsonObject;
                    var drv = make();
                    drv.ConnId = cid; drv.Adapter = this;
                    drv.Config = J.FromNode(cfg) as Dictionary<string, object> ?? new Dictionary<string, object>();
                    c = new Conn(this, cid, drv);
                    conns[cid] = c;
                    try
                    {
                        await Conn.WithTimeout(c.Do(() => drv.Open(drv.Config)), (int)J.Num(cfg?["timeout_ms"], 5000));
                        c.Opened = true;
                    }
                    catch (Exception e)
                    {
                        conns.TryRemove(cid, out _);
                        c.Abandon();
                        Ack(rid, "error", ErrText(e));
                        break;
                    }
                    Ack(rid);
                    break;
                }
                case "define":
                {
                    if (c == null) { Ack(rid, "error", $"connection {cid} is not open"); break; }
                    var tags = (d["tags"] as JsonArray ?? new JsonArray()).OfType<JsonObject>().Select(x => new Tag(x)).ToList();
                    var errs = new JsonObject();
                    foreach (var t in tags)
                    {
                        string e;
                        try { e = c.Drv.CheckAddress(t); } catch (Exception x) { e = ErrText(x); }
                        if (!string.IsNullOrEmpty(e)) errs[t.Name] = e;
                    }
                    var good = new Dictionary<string, Tag>();
                    foreach (var t in tags) if (!errs.ContainsKey(t.Name)) good[t.Name] = t;
                    c.Tags = good;
                    c.Drv.Tags = new Dictionary<string, Tag>(good);
                    c.WatchdogMs = (int)J.Num(d["watchdog_ms"], 0);
                    c.Safe = (d["safe"] as JsonArray ?? new JsonArray()).OfType<JsonArray>().Where(x => x.Count >= 2)
                        .Select(x => (J.Str(x[0]), J.FromNode(x[1]))).ToList();
                    Ack(rid, "errors", errs);
                    c.Status("online");
                    c.Start();
                    break;
                }
                case "write":
                {
                    var raw = (d["items"] as JsonArray ?? new JsonArray()).OfType<JsonArray>().Where(x => x.Count >= 1).ToList();
                    var results = new JsonArray();
                    if (c == null || !c.Opened)
                    {
                        foreach (var x in raw) results.Add(new JsonArray(J.Clone(x[0]), false, "connection not open"));
                        Ack(rid, "results", results);
                        break;
                    }
                    var items = raw.Select(x => (Tag: J.Str(x[0]), Value: J.FromNode(x.Count > 1 ? x[1] : null))).ToList();
                    var tagsNow = c.Tags;
                    var bad = new Dictionary<string, string>();
                    foreach (var it in items)
                        if (!tagsNow.TryGetValue(it.Tag, out var t) || !t.Writable) bad[it.Tag] = "unknown or read-only tag";
                    var todo = items.Where(x => !bad.ContainsKey(x.Tag)).ToList();
                    var res = new Dictionary<string, string>();
                    if (todo.Count > 0)
                    {
                        try
                        {
                            var got = await Conn.WithTimeout(c.Run(() => c.Drv.Write(todo)), (int)J.Num(d["deadline_ms"], 2000));
                            if (got != null) foreach (var kv in got) res[kv.Key] = kv.Value;
                        }
                        catch (DeadlineException) { foreach (var x in todo) res[x.Tag] = "deadline exceeded"; }
                        catch (Exception e) { foreach (var x in todo) res[x.Tag] = ErrText(e); }
                    }
                    foreach (var kv in bad) res[kv.Key] = kv.Value;
                    foreach (var x in items)
                    {
                        res.TryGetValue(x.Tag, out var e);
                        results.Add(new JsonArray(x.Tag, string.IsNullOrEmpty(e), e ?? ""));
                    }
                    Ack(rid, "results", results);
                    break;
                }
                case "safe_state":
                    if (c != null) await c.WriteSafe(J.Str(d["reason"]) is { Length: > 0 } why ? why : "requested");
                    Ack(rid);
                    break;
                case "browse":
                {
                    if (c == null) { Ack(rid, "error", $"connection {cid} is not open"); break; }
                    string path = J.Str(d["path"]);
                    try
                    {
                        var items = await Conn.WithTimeout(c.Run(() => c.Drv.Browse(path)?.ToList() ?? new List<object>()), 10000);
                        Ack(rid, "items", J.ToNode(items));
                    }
                    catch (NotSupportedException) { Ack(rid, "error", "browse not supported"); }
                    catch (Exception e) { Ack(rid, "error", ErrText(e)); }
                    break;
                }
                case "close":
                    if (c != null)
                    {
                        await c.Stop();
                        conns.TryRemove(cid, out _);
                    }
                    Ack(rid);
                    break;
                default:
                    Ack(rid, "error", $"unknown op {op}");   // 没有 id 的不认识消息：Ack 什么也不发
                    break;
            }
        }

        /// <summary>适配器侧看门狗：主程序超过 watchdog_ms 没消息 → 写安全值、报 degraded；恢复后报 online。另外每秒发一次 ping。</summary>
        async Task Watchdog(CancellationToken ct)
        {
            long lastPing = long.MinValue;
            while (!ct.IsCancellationRequested)
            {
                try { await Task.Delay(50, ct); } catch (OperationCanceledException) { return; }
                long now = Clock;
                if (lastPing == long.MinValue || now - lastPing >= 1000)
                {
                    lastPing = now;
                    Emit(new JsonObject { ["op"] = "ping", ["t"] = NowMs() });
                }
                long quiet = now - Interlocked.Read(ref lastRx);
                foreach (var c in conns.Values.ToList())
                {
                    int wd = c.WatchdogMs;
                    if (wd <= 0) continue;
                    if (quiet > wd && !c.Tripped)
                    {
                        c.Tripped = true;
                        await c.WriteSafe("watchdog");
                        c.Status("degraded", "server heartbeat lost, safe values written");
                    }
                    else if (quiet <= wd && c.Tripped)
                    {
                        c.Tripped = false;
                        c.Status(c.Opened ? "online" : "offline");
                    }
                }
            }
        }

        async Task CloseAll(string why)
        {
            foreach (var c in conns.Values.ToList())
            {
                await c.WriteSafe(why);
                await c.Stop();
            }
            conns.Clear();
        }

        /// <summary>recv() → 一条消息，或 null（对端关了）。</summary>
        async Task Serve(Func<Task<string>> recv)
        {
            Interlocked.Exchange(ref lastRx, Clock);
            Emit(Hello());                                           // hello 必须是第一条：先发 hello 再起看门狗（它会发 ping）
            var cts = new CancellationTokenSource();
            var wd = Task.Run(() => Watchdog(cts.Token));
            try
            {
                while (true)
                {
                    var line = await recv();
                    if (line == null) break;
                    line = line.Trim();
                    if (line.Length == 0) continue;
                    JsonObject d;
                    try { d = JsonNode.Parse(line) as JsonObject; } catch (Exception) { d = null; }
                    if (d == null)
                    {
                        Console.Error.WriteLine("[sdap] bad json: " + (line.Length > 200 ? line.Substring(0, 200) : line));
                        continue;
                    }
                    try { await Handle(d); } catch (Exception e) { Console.Error.WriteLine("[sdap] " + e); }
                }
            }
            finally
            {
                cts.Cancel();
                try { await wd; } catch (Exception) { }
                await CloseAll("server gone");
            }
        }

        // ---------------- 传输
        public async Task RunStdioAsync()
        {
            var utf8 = new UTF8Encoding(false);
            var stdout = new StreamWriter(Console.OpenStandardOutput(), utf8) { NewLine = "\n" };
            var stderr = TextWriter.Synchronized(new StreamWriter(Console.OpenStandardError(), utf8) { AutoFlush = true });
            Console.SetError(stderr);
            Console.SetOut(stderr);                                  // 用户的 Console.WriteLine 不能混进协议
            output = s => { lock (outLock) { stdout.Write(s); stdout.Write('\n'); stdout.Flush(); } };
            var inbox = new BlockingCollection<string>();
            var reader = new Thread(() =>
            {
                try
                {
                    using (var r = new StreamReader(Console.OpenStandardInput(), utf8))
                        for (string l; (l = r.ReadLine()) != null;) inbox.Add(l);
                }
                catch (Exception e) { Console.Error.WriteLine("[sdap] stdin: " + e.Message); }
                inbox.CompleteAdding();
            }) { IsBackground = true, Name = "sdap-stdin" };
            reader.Start();
            await Serve(() => Task.Run(() => inbox.TryTake(out var l, Timeout.Infinite) ? l : null));
        }

        public async Task RunWsAsync(string url, string token = "")
        {
            int k = 0;
            while (true)
            {
                var ws = new ClientWebSocket();
                var outQ = new BlockingCollection<string>();
                try
                {
                    if (!string.IsNullOrEmpty(token)) ws.Options.SetRequestHeader("Authorization", "Bearer " + token);
                    await ws.ConnectAsync(new Uri(url), CancellationToken.None);
                    k = 0;
                    Console.Error.WriteLine($"[sdap] connected to {url}");
                    var sender = new Thread(() =>
                    {
                        foreach (var s in outQ.GetConsumingEnumerable())
                        {
                            try { ws.SendAsync(new ArraySegment<byte>(Encoding.UTF8.GetBytes(s)), WebSocketMessageType.Text, true, CancellationToken.None).GetAwaiter().GetResult(); }
                            catch (Exception) { /* 连接断了：接收那边会发现 */ }
                        }
                    }) { IsBackground = true, Name = "sdap-ws-send" };
                    sender.Start();
                    output = s => { try { outQ.Add(s); } catch (InvalidOperationException) { } };
                    await Serve(() => Receive(ws));
                    output = null;
                    outQ.CompleteAdding();
                    sender.Join(2000);
                    try { await Conn.WithTimeout(ws.CloseAsync(WebSocketCloseStatus.NormalClosure, "", CancellationToken.None), 2000); } catch (Exception) { }
                }
                catch (Exception e)
                {
                    Console.Error.WriteLine($"[sdap] {url}: {ErrText(e)}");
                }
                finally
                {
                    output = null;
                    outQ.CompleteAdding();
                    ws.Dispose();
                }
                await Task.Delay(Backoff[Math.Min(k, Backoff.Length - 1)]);
                k++;
            }
        }

        static async Task<string> Receive(ClientWebSocket ws)
        {
            var buf = new byte[16384];
            var ms = new MemoryStream();
            try
            {
                while (true)
                {
                    var r = await ws.ReceiveAsync(new ArraySegment<byte>(buf), CancellationToken.None);
                    if (r.MessageType == WebSocketMessageType.Close) return null;
                    ms.Write(buf, 0, r.Count);
                    if (r.EndOfMessage) return Encoding.UTF8.GetString(ms.ToArray());
                }
            }
            catch (Exception)
            {
                return null;                                         // 连接关了
            }
        }

        /// <summary>解析 --server / --token（或环境变量 SDAP_URL / SDAP_TOKEN），没有 server 就走 stdio。返回进程退出码。</summary>
        public int Run(string[] args)
        {
            string server = Environment.GetEnvironmentVariable("SDAP_URL") ?? "";
            string token = Environment.GetEnvironmentVariable("SDAP_TOKEN") ?? "";
            for (int i = 0; i < args.Length; i++)
            {
                string a = args[i], key = a, val = null;
                int eq = a.IndexOf('=');
                if (a.StartsWith("--") && eq > 0) { key = a.Substring(0, eq); val = a.Substring(eq + 1); }
                if (key == "--server") server = val ?? (i + 1 < args.Length ? args[++i] : "");
                else if (key == "--token") token = val ?? (i + 1 < args.Length ? args[++i] : "");
                else if (key == "-h" || key == "--help")
                {
                    Console.WriteLine($"{Name} (SimFactory device adapter, {Protocol})");
                    Console.WriteLine("  --server ws://host:8800/api/adapter/v1   (omit for stdio; env SDAP_URL)");
                    Console.WriteLine("  --token  TOKEN                           (adapter token; env SDAP_TOKEN)");
                    return 0;
                }
                else
                {
                    Console.Error.WriteLine($"[sdap] unknown argument {a}");
                    return 2;
                }
            }
            try
            {
                (server.Length > 0 ? RunWsAsync(server, token) : RunStdioAsync()).GetAwaiter().GetResult();
                return 0;
            }
            catch (Exception e)
            {
                Console.Error.WriteLine("[sdap] " + ErrText(e));
                return 1;
            }
        }
    }
}
