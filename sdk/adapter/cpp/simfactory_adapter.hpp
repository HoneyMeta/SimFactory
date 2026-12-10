// Copyright 2026 蜂元科技（郑州）有限责任公司
// SPDX-License-Identifier: Apache-2.0
//
// SimFactory 设备适配器 SDK（C++17，header-only，SDAP v1）。只有 stdio 模式：由 SimFactory 拉起，stdin / stdout 每行一个 JSON。
// 要 WebSocket 拨入请用 Python / C# / Node 版 SDK。自带一个够用的小 JSON（解析 / 生成），不依赖任何第三方库。
// 行为和 Python 版 simfactory_adapter.py 一致，协议说明见 docs/adapter-protocol.md。
//
// 写一个驱动：
//
//     #include "simfactory_adapter.hpp"
//     class MyDriver : public sdap::Driver {
//      public:
//       static sdap::DriverInfo info() { sdap::DriverInfo i; i.type = "my_device"; i.label = "我的设备"; return i; }
//       void open(const sdap::Json& config) override { ... }                 // 失败抛异常（按 1 / 2 / 5 / 10 s 重试）
//       sdap::Values read(const sdap::TagMap& tags) override { ... }         // {点名: 值} 或 {点名: Reading(值, "uncertain", 时间戳)}
//       sdap::Results write(const sdap::Items& items) override { ... }       // {点名: ""（成功）或错误说明}
//       void close() override { ... }
//     };
//     int main(int argc, char** argv) { return sdap::Adapter("my-adapter", "我的适配器").add<MyDriver>().run(argc, argv); }
//
// 线程：每条连接一个专用线程，驱动的方法都在这个线程上调用（同一连接不会并发，厂商库的句柄只在一个线程里用）。
// stdout 只走协议：SDK 启动时把 fd 1 转到 stderr，printf / std::cout 打的日志都进 stderr。
#pragma once

#include <algorithm>
#include <atomic>
#include <cctype>
#include <cerrno>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <csignal>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <functional>
#include <future>
#include <initializer_list>
#include <iostream>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include <stdexcept>
#include <string>
#include <thread>
#include <type_traits>
#include <utility>
#include <vector>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#else
#include <unistd.h>
#endif

namespace sdap {

inline constexpr const char* PROTOCOL = "sdap/1";
inline constexpr const char* SDK_VERSION = "1.0.0";

// =====================================================================  JSON
class Json {
 public:
  enum class Type { Null, Bool, Int, Real, String, Array, Object };
  using Array = std::vector<Json>;
  using Object = std::vector<std::pair<std::string, Json>>;   // 保持键的顺序

  Json() = default;
  Json(std::nullptr_t) {}
  Json(bool b) : t_(Type::Bool), b_(b) {}
  template <class T, std::enable_if_t<std::is_integral_v<T> && !std::is_same_v<T, bool>, int> = 0>
  Json(T v) : t_(Type::Int), i_(static_cast<int64_t>(v)) {}
  template <class T, std::enable_if_t<std::is_floating_point_v<T>, int> = 0>
  Json(T v) : t_(Type::Real), d_(static_cast<double>(v)) {}
  Json(const char* s) : t_(Type::String), s_(s ? s : "") {}
  Json(std::string s) : t_(Type::String), s_(std::move(s)) {}

  static Json array() { Json j; j.t_ = Type::Array; return j; }
  static Json object() { Json j; j.t_ = Type::Object; return j; }
  static Json arr(std::initializer_list<Json> xs) { Json j = array(); j.a_.assign(xs.begin(), xs.end()); return j; }
  static Json obj(std::initializer_list<std::pair<std::string, Json>> kv) {
    Json j = object();
    for (auto& p : kv) j.set(p.first, p.second);
    return j;
  }

  Type type() const { return t_; }
  bool is_null() const { return t_ == Type::Null; }
  bool is_bool() const { return t_ == Type::Bool; }
  bool is_number() const { return t_ == Type::Int || t_ == Type::Real; }
  bool is_string() const { return t_ == Type::String; }
  bool is_array() const { return t_ == Type::Array; }
  bool is_object() const { return t_ == Type::Object; }

  bool as_bool() const { return t_ == Type::Bool && b_; }
  int64_t as_int(int64_t def = 0) const { return t_ == Type::Int ? i_ : t_ == Type::Real ? static_cast<int64_t>(d_) : def; }
  double as_double(double def = 0) const { return t_ == Type::Int ? static_cast<double>(i_) : t_ == Type::Real ? d_ : def; }
  const std::string& str() const { static const std::string empty; return t_ == Type::String ? s_ : empty; }
  std::string as_string() const { return t_ == Type::String ? s_ : t_ == Type::Null ? std::string() : dump(); }
  /// 和 Python 的 bool(x) 一样：null、false、0、""、[]、{} 为假。
  bool truthy() const {
    switch (t_) {
      case Type::Bool: return b_;
      case Type::Int: return i_ != 0;
      case Type::Real: return d_ != 0;
      case Type::String: return !s_.empty();
      case Type::Array: return !a_.empty();
      case Type::Object: return !o_.empty();
      default: return false;
    }
  }

  const Array& items() const { static const Array empty; return t_ == Type::Array ? a_ : empty; }
  const Object& members() const { static const Object empty; return t_ == Type::Object ? o_ : empty; }
  size_t size() const { return t_ == Type::Array ? a_.size() : t_ == Type::Object ? o_.size() : 0; }
  bool has(const std::string& k) const {
    for (auto& kv : members()) if (kv.first == k) return true;
    return false;
  }
  const Json& operator[](const std::string& k) const {
    for (auto& kv : members()) if (kv.first == k) return kv.second;
    return null_ref();
  }
  const Json& operator[](size_t i) const { return t_ == Type::Array && i < a_.size() ? a_[i] : null_ref(); }

  Json& set(const std::string& k, Json v) {
    if (t_ != Type::Object) *this = object();
    for (auto& kv : o_) if (kv.first == k) { kv.second = std::move(v); return *this; }
    o_.emplace_back(k, std::move(v));
    return *this;
  }
  Json& push(Json v) {
    if (t_ != Type::Array) *this = array();
    a_.push_back(std::move(v));
    return *this;
  }

  bool operator==(const Json& o) const {
    if (t_ == Type::Int && o.t_ == Type::Int) return i_ == o.i_;
    if (is_number() && o.is_number()) return as_double() == o.as_double();
    if (t_ != o.t_) return false;
    switch (t_) {
      case Type::Null: return true;
      case Type::Bool: return b_ == o.b_;
      case Type::String: return s_ == o.s_;
      case Type::Array: return a_ == o.a_;
      case Type::Object: return o_ == o.o_;
      default: return false;
    }
  }
  bool operator!=(const Json& o) const { return !(*this == o); }

  std::string dump() const { std::string out; dump_to(out); return out; }
  static Json parse(const std::string& s) {
    Parser p{s};
    Json v = p.value(0);
    p.ws();
    if (p.i != s.size()) p.fail("trailing characters");
    return v;
  }

 private:
  Type t_ = Type::Null;
  bool b_ = false;
  int64_t i_ = 0;
  double d_ = 0;
  std::string s_;
  Array a_;
  Object o_;

  static const Json& null_ref() { static const Json n; return n; }

  void dump_to(std::string& out) const {
    switch (t_) {
      case Type::Null: out += "null"; break;
      case Type::Bool: out += b_ ? "true" : "false"; break;
      case Type::Int: out += std::to_string(i_); break;
      case Type::Real: {
        if (!std::isfinite(d_)) { out += "null"; break; }
        char buf[40];
        std::snprintf(buf, sizeof buf, "%.15g", d_);
        if (std::strtod(buf, nullptr) != d_) std::snprintf(buf, sizeof buf, "%.17g", d_);
        out += buf;
        break;
      }
      case Type::String: quote(out, s_); break;
      case Type::Array:
        out += '[';
        for (size_t i = 0; i < a_.size(); ++i) { if (i) out += ','; a_[i].dump_to(out); }
        out += ']';
        break;
      case Type::Object:
        out += '{';
        for (size_t i = 0; i < o_.size(); ++i) {
          if (i) out += ',';
          quote(out, o_[i].first);
          out += ':';
          o_[i].second.dump_to(out);
        }
        out += '}';
        break;
    }
  }

  static void quote(std::string& out, const std::string& s) {
    out += '"';
    for (unsigned char c : s) {
      switch (c) {
        case '"': out += "\\\""; break;
        case '\\': out += "\\\\"; break;
        case '\n': out += "\\n"; break;
        case '\r': out += "\\r"; break;
        case '\t': out += "\\t"; break;
        case '\b': out += "\\b"; break;
        case '\f': out += "\\f"; break;
        default:
          if (c < 0x20) {
            char buf[8];
            std::snprintf(buf, sizeof buf, "\\u%04x", c);
            out += buf;
          } else {
            out += static_cast<char>(c);                     // UTF-8 原样输出
          }
      }
    }
    out += '"';
  }

  struct Parser {
    const std::string& s;
    size_t i = 0;

    [[noreturn]] void fail(const char* what) const { throw std::runtime_error(std::string("json: ") + what + " at " + std::to_string(i)); }
    void ws() { while (i < s.size() && (s[i] == ' ' || s[i] == '\t' || s[i] == '\n' || s[i] == '\r')) ++i; }
    char peek() { ws(); if (i >= s.size()) fail("unexpected end"); return s[i]; }
    bool word(const char* w) {
      size_t n = std::strlen(w);
      if (s.compare(i, n, w) != 0) return false;
      i += n;
      return true;
    }

    Json value(int depth) {
      if (depth > 256) fail("too deep");
      char c = peek();
      if (c == '{') {
        ++i;
        Json o = Json::object();
        if (peek() == '}') { ++i; return o; }
        for (;;) {
          if (peek() != '"') fail("expected key");
          std::string k = string();
          if (peek() != ':') fail("expected ':'");
          ++i;
          o.set(k, value(depth + 1));
          c = peek();
          ++i;
          if (c == '}') return o;
          if (c != ',') fail("expected ',' or '}'");
        }
      }
      if (c == '[') {
        ++i;
        Json a = Json::array();
        if (peek() == ']') { ++i; return a; }
        for (;;) {
          a.a_.push_back(value(depth + 1));
          c = peek();
          ++i;
          if (c == ']') return a;
          if (c != ',') fail("expected ',' or ']'");
        }
      }
      if (c == '"') return Json(string());
      if (word("true")) return Json(true);
      if (word("false")) return Json(false);
      if (word("null")) return Json();
      return number();
    }

    Json number() {
      size_t b = i;
      bool real = false;
      if (i < s.size() && (s[i] == '-' || s[i] == '+')) ++i;
      while (i < s.size() && (std::isdigit(static_cast<unsigned char>(s[i])) || std::strchr(".eE+-", s[i]))) {
        if (std::strchr(".eE", s[i])) real = true;
        ++i;
      }
      std::string t = s.substr(b, i - b);
      if (t.empty() || t == "-") fail("bad value");
      char* end = nullptr;
      if (!real) {
        errno = 0;
        long long v = std::strtoll(t.c_str(), &end, 10);
        if (errno == 0 && *end == '\0') return Json(static_cast<int64_t>(v));
      }
      double d = std::strtod(t.c_str(), &end);
      if (*end != '\0') fail("bad number");
      return Json(d);
    }

    unsigned hex4() {
      if (i + 4 > s.size()) fail("bad \\u escape");
      unsigned v = 0;
      for (int k = 0; k < 4; ++k) {
        char c = s[i++];
        v <<= 4;
        if (c >= '0' && c <= '9') v |= static_cast<unsigned>(c - '0');
        else if (c >= 'a' && c <= 'f') v |= static_cast<unsigned>(c - 'a' + 10);
        else if (c >= 'A' && c <= 'F') v |= static_cast<unsigned>(c - 'A' + 10);
        else fail("bad \\u escape");
      }
      return v;
    }

    static void utf8(std::string& out, unsigned cp) {
      if (cp < 0x80) { out += static_cast<char>(cp); }
      else if (cp < 0x800) { out += static_cast<char>(0xC0 | (cp >> 6)); out += static_cast<char>(0x80 | (cp & 0x3F)); }
      else if (cp < 0x10000) {
        out += static_cast<char>(0xE0 | (cp >> 12)); out += static_cast<char>(0x80 | ((cp >> 6) & 0x3F)); out += static_cast<char>(0x80 | (cp & 0x3F));
      } else {
        out += static_cast<char>(0xF0 | (cp >> 18)); out += static_cast<char>(0x80 | ((cp >> 12) & 0x3F));
        out += static_cast<char>(0x80 | ((cp >> 6) & 0x3F)); out += static_cast<char>(0x80 | (cp & 0x3F));
      }
    }

    std::string string() {
      ++i;                                                   // 开头的 "
      std::string out;
      for (;;) {
        if (i >= s.size()) fail("unterminated string");
        char c = s[i++];
        if (c == '"') return out;
        if (c != '\\') { out += c; continue; }
        if (i >= s.size()) fail("bad escape");
        char e = s[i++];
        switch (e) {
          case '"': out += '"'; break;
          case '\\': out += '\\'; break;
          case '/': out += '/'; break;
          case 'b': out += '\b'; break;
          case 'f': out += '\f'; break;
          case 'n': out += '\n'; break;
          case 'r': out += '\r'; break;
          case 't': out += '\t'; break;
          case 'u': {
            unsigned cp = hex4();
            if (cp >= 0xD800 && cp <= 0xDBFF && i + 1 < s.size() && s[i] == '\\' && s[i + 1] == 'u') {
              i += 2;
              unsigned lo = hex4();
              if (lo >= 0xDC00 && lo <= 0xDFFF) cp = 0x10000 + ((cp - 0xD800) << 10) + (lo - 0xDC00);
              else { utf8(out, cp); cp = lo; }
            }
            utf8(out, cp);
            break;
          }
          default: fail("bad escape");
        }
      }
    }
  };
};

// =====================================================================  小工具
inline int64_t now_ms() {
  return std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::system_clock::now().time_since_epoch()).count();
}
inline int64_t mono_ms() {
  return std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now().time_since_epoch()).count();
}
inline std::string trim(const std::string& s) {
  size_t b = s.find_first_not_of(" \t\r\n"), e = s.find_last_not_of(" \t\r\n");
  return b == std::string::npos ? std::string() : s.substr(b, e - b + 1);
}
inline std::string upper(std::string s) {
  for (auto& c : s) c = static_cast<char>(std::toupper(static_cast<unsigned char>(c)));
  return s;
}
/// Python 的 str(x or '')。
inline std::string pystr(const Json& j) {
  if (!j.truthy()) return "";
  if (j.is_bool()) return "True";
  return j.as_string();
}
/// Python 的 float(x or 默认值)：缺省、0、false、空串都取默认值；字符串按数字解析。
inline double num(const Json& j, double def) {
  double v = 0;
  if (j.is_number()) v = j.as_double();
  else if (j.is_bool()) v = j.as_bool() ? 1 : 0;
  else if (j.is_string()) v = std::strtod(j.str().c_str(), nullptr);
  return v == 0 || std::isnan(v) ? def : v;
}
/// 给 DriverInfo::tag_templates 用。
inline Json tag_template(const std::string& address, const std::string& dtype, const std::string& access, const std::string& label = "") {
  return Json::obj({{"address", address}, {"dtype", dtype}, {"access", access}, {"label", label}});
}

// =====================================================================  驱动接口
/// 一个点：name 点名，address 地址，dtype 类型（BOOL / INT / DINT / REAL / STRING …），access r / w / rw。
struct Tag {
  std::string name, address, dtype = "BOOL", access = "r";
  int scan_ms = 0;
  double deadband = 0;
  bool readable() const { return access.find('r') != std::string::npos; }
  bool writable() const { return access.find('w') != std::string::npos; }
};

/// 一个读数：值 + 质量（good / uncertain / bad / stale）+ 设备时间戳（可选，unix ms）。可以直接用值隐式构造。
struct Reading {
  Json value;
  std::string quality = "good";
  std::optional<int64_t> ts;
  Reading() = default;
  template <class T, std::enable_if_t<!std::is_same_v<std::decay_t<T>, Reading>, int> = 0>
  Reading(T&& v) : value(std::forward<T>(v)) {}
  Reading(Json v, std::string q, std::optional<int64_t> t = std::nullopt) : value(std::move(v)), quality(std::move(q)), ts(t) {}
};

using TagMap = std::map<std::string, Tag>;
using Values = std::map<std::string, Reading>;
using Items = std::vector<std::pair<std::string, Json>>;
using Results = std::map<std::string, std::string>;

/// browse 不支持时抛这个（默认实现就是）。
struct NotSupported : std::runtime_error {
  NotSupported() : std::runtime_error("not supported") {}
};

/// 驱动的自我介绍（hello 里发给 SimFactory）。
struct DriverInfo {
  std::string type, label;                                   // type：小写字母、数字、_ . -，全局唯一
  std::vector<std::string> caps{"read", "write"};
  Json config_schema = Json::obj({{"type", "object"}, {"properties", Json::object()}});
  std::string address_help;
  Json tag_templates = Json::array();                        // 用 tag_template(...) 填
};

class Adapter;

/// 驱动基类：一个对象 = 一条连接。方法都在这条连接自己的线程上调用。
class Driver {
 public:
  virtual ~Driver() = default;
  virtual void open(const Json& config) { (void)config; }
  virtual Values read(const TagMap& tags) { (void)tags; return {}; }
  virtual Results write(const Items& items) {
    Results r;
    for (auto& it : items) r[it.first] = "not supported";
    return r;
  }
  virtual void close() {}
  /// "" = 地址合法，否则返回错误说明（define 时逐点调用）。
  virtual std::string check_address(const Tag& t) { return trim(t.address).empty() ? "empty address" : ""; }
  /// 返回点列表（JSON 数组）；不支持就别覆盖。
  virtual Json browse(const std::string& path) { (void)path; throw NotSupported(); }

  void log(const std::string& level, const std::string& msg);
  /// 原始报文给 SimFactory 的报文查看器（可选）：dir "tx" / "rx"。
  void trace(const std::string& dir, const std::vector<uint8_t>& data, const std::string& text = "");
  void trace(const std::string& dir, const std::string& text);

  const std::string& conn_id() const { return conn_id_; }
  const Json& config() const { return config_; }
  const TagMap& tags() const { return tags_; }               // define 之后的全部点

 private:
  friend class Adapter;
  Adapter* adapter_ = nullptr;
  std::string conn_id_;
  Json config_;
  TagMap tags_;
};

// =====================================================================  适配器
class Adapter {
 public:
  explicit Adapter(std::string id, std::string name = "", std::string version = "1.0.0", std::string vendor = "", std::string lang = "cpp")
      : id_(std::move(id)), name_(name.empty() ? id_ : std::move(name)), version_(std::move(version)), vendor_(std::move(vendor)), lang_(std::move(lang)) {}

  /// D 需要一个 static DriverInfo info() 和默认构造函数。
  template <class D>
  Adapter& add() {
    return add(D::info(), [] { return std::unique_ptr<Driver>(new D()); });
  }
  Adapter& add(DriverInfo info, std::function<std::unique_ptr<Driver>()> make) {
    if (info.type.empty()) throw std::invalid_argument("driver needs a type");
    if (!factories_.count(info.type)) order_.push_back(info.type);
    factories_[info.type] = std::move(make);
    infos_[info.type] = std::move(info);
    return *this;
  }

  void emit(const Json& d) {
    std::string s = d.dump();
    s += '\n';
    std::lock_guard<std::mutex> lk(out_mu_);
    if (!out_) return;
    std::fwrite(s.data(), 1, s.size(), out_);
    std::fflush(out_);
  }

  /// 主循环：读 stdin 直到 EOF，然后写安全值、关掉所有连接，返回退出码。
  int run(int argc, char** argv) {
    for (int i = 1; i < argc; ++i) {
      std::string a = argv[i];
      if (a == "-h" || a == "--help") {
        std::printf("%s (SimFactory device adapter, %s, C++ SDK: stdio only)\n", name_.c_str(), PROTOCOL);
        return 0;
      }
      std::fprintf(stderr, "[sdap] %s: the C++ SDK has no WebSocket mode; run it over stdio (or use the Python / C# / Node SDK)\n", a.c_str());
      return 2;
    }
    if (const char* u = std::getenv("SDAP_URL"); u && *u) {
      std::fprintf(stderr, "[sdap] SDAP_URL is set but the C++ SDK has no WebSocket mode; run it over stdio\n");
      return 2;
    }
    setup_stdio();
    last_rx_ = mono_ms();
    emit(hello());                                           // hello 必须是第一条，之后才起看门狗（它会发 ping）
    std::thread wd([this] { watchdog(); });
    std::string line;
    while (std::getline(std::cin, line)) {
      std::string s = trim(line);
      if (s.empty()) continue;
      Json d;
      try { d = Json::parse(s); } catch (const std::exception&) { d = Json(); }
      if (!d.is_object()) {
        std::fprintf(stderr, "[sdap] bad json: %s\n", s.substr(0, 200).c_str());
        continue;
      }
      try { handle(d); } catch (const std::exception& e) { std::fprintf(stderr, "[sdap] %s\n", e.what()); }
    }
    {
      std::lock_guard<std::mutex> lk(wd_mu_);
      wd_stop_ = true;
    }
    wd_cv_.notify_all();
    wd.join();
    close_all("server gone");
    std::fflush(out_);
    if (detached_) {                                         // 有驱动卡死没退出：不等它，直接结束进程
      std::fflush(stderr);
      std::_Exit(0);
    }
    return 0;
  }

 private:
  // ---------------------------------------------------------------- 一条连接
  struct Conn : std::enable_shared_from_this<Conn> {
    Adapter& ad;
    std::string id;
    std::unique_ptr<Driver> drv;
    std::mutex mu;                                           // 保护 jobs / quit / scanning / next_scan / tags / safe
    std::condition_variable cv;
    std::deque<std::function<void()>> jobs;
    bool quit = false, scanning = false;
    int64_t next_scan = 0;
    TagMap tags;
    Items safe;
    std::atomic<bool> opened{false}, tripped{false};
    std::atomic<int> watchdog_ms{0};
    std::mutex st_mu;
    std::string state, error;
    std::map<std::string, std::pair<Json, std::string>> last;   // 以下只在连接线程上用
    int64_t full_t = 0;
    bool full_due = true;
    int k = 0;
    std::thread th;

    Conn(Adapter& a, std::string i, std::unique_ptr<Driver> d) : ad(a), id(std::move(i)), drv(std::move(d)) {}

    void start() {
      auto self = shared_from_this();
      th = std::thread([self] { self->loop(); });
    }

    template <class F>
    auto post(F f) -> std::future<decltype(f())> {
      using R = decltype(f());
      auto task = std::make_shared<std::packaged_task<R()>>(std::move(f));
      auto fut = task->get_future();
      {
        std::lock_guard<std::mutex> lk(mu);
        jobs.emplace_back([task] { (*task)(); });
      }
      cv.notify_all();
      return fut;
    }

    void loop() {
      std::unique_lock<std::mutex> lk(mu);
      for (;;) {
        if (!jobs.empty()) {
          auto job = std::move(jobs.front());
          jobs.pop_front();
          lk.unlock();
          job();
          lk.lock();
          continue;
        }
        if (quit) break;
        if (!scanning) { cv.wait(lk); continue; }
        int64_t now = mono_ms();
        if (now < next_scan) { cv.wait_for(lk, std::chrono::milliseconds(next_scan - now)); continue; }
        lk.unlock();
        int64_t next = scan_step();
        lk.lock();
        next_scan = next;
      }
    }

    void start_scan() {
      {
        std::lock_guard<std::mutex> lk(mu);
        if (scanning) return;
        scanning = true;
        next_scan = mono_ms();
      }
      cv.notify_all();
    }

    void status(const std::string& st, const std::string& err = "") {
      std::lock_guard<std::mutex> lk(st_mu);
      if (st == state && err == error) return;
      state = st;
      error = err;
      Json d = Json::obj({{"op", "status"}, {"conn", id}, {"state", st}});
      if (!err.empty()) d.set("error", err);
      ad.emit(d);
    }

    /// 扫一次：没连上就连（失败按 1/2/5/10 s 退避），读全部可读点，报变化。返回下一次的时间。
    int64_t scan_step() {
      static const int backoff[] = {1000, 2000, 5000, 10000};
      if (!opened) {
        std::string err;
        try { drv->open(drv->config()); } catch (const std::exception& e) { err = e.what(); } catch (...) { err = "unknown error"; }
        if (!err.empty()) {
          status("offline", err);
          return mono_ms() + backoff[std::min(k++, 3)];
        }
        opened = true;
        k = 0;
        last.clear();
        full_due = true;
        status(tripped ? "degraded" : "online");
      }
      TagMap all, rd;
      {
        std::lock_guard<std::mutex> lk(mu);
        all = tags;
      }
      int per = 0;
      for (auto& kv : all) {
        if (!kv.second.readable()) continue;
        rd.insert(kv);
        if (kv.second.scan_ms > 0 && (per == 0 || kv.second.scan_ms < per)) per = kv.second.scan_ms;
      }
      if (per == 0) per = static_cast<int>(num(drv->config()["poll_ms"], 100));
      int64_t t0 = mono_ms();
      if (!rd.empty()) {
        Values got;
        std::string err;
        try { got = drv->read(rd); } catch (const std::exception& e) { err = e.what(); } catch (...) { err = "unknown error"; }
        if (!err.empty()) {
          opened = false;
          status("offline", err);
          try { drv->close(); } catch (...) {}
          return mono_ms();                                  // 马上重连
        }
        report(got, all);
      }
      return std::max(mono_ms() + 5, t0 + per);
    }

    void report(const Values& got, const TagMap& all) {
      int64_t now = mono_ms();
      bool full = full_due || now - full_t >= 5000;            // 每 5 s 补一次全量
      Json rows = Json::array();
      for (auto& [n, r] : got) {
        auto t = all.find(n);
        if (t == all.end()) continue;
        const std::string& rq = r.quality;
        std::string q = (rq == "good" || rq == "uncertain" || rq == "bad" || rq == "stale") ? rq : "bad";
        auto old = last.find(n);
        bool changed;
        if (old == last.end() || old->second.second != q) changed = true;
        else if (t->second.deadband > 0 && r.value.is_number() && old->second.first.is_number())
          changed = std::fabs(r.value.as_double() - old->second.first.as_double()) > t->second.deadband;
        else changed = old->second.first != r.value;
        if (changed || full) {
          rows.push(Json::arr({n, r.value, q, r.ts ? Json(*r.ts) : Json()}));
          last[n] = {r.value, q};
        }
      }
      if (full) { full_t = now; full_due = false; }
      if (rows.size()) ad.emit(Json::obj({{"op", "data"}, {"conn", id}, {"t", now_ms()}, {"values", rows}}));
    }

    void write_safe(const std::string& why) {
      Items items;
      {
        std::lock_guard<std::mutex> lk(mu);
        for (auto& kv : safe) if (tags.count(kv.first)) items.push_back(kv);
      }
      if (items.empty() || !opened) return;
      auto self = shared_from_this();
      auto fut = post([self, items] { return self->drv->write(items); });
      Results res;
      std::string err;
      if (Adapter::wait(fut, 2000, res, err) != Got::Ok) {
        drv->log("error", "safe state (" + why + ") failed: " + err);
        return;
      }
      std::string msg = "safe state (" + why + "):", bad;
      for (auto& it : items) msg += " " + it.first + "=" + it.second.dump();
      for (auto& kv : res) if (!kv.second.empty()) bad += " " + kv.first + ": " + kv.second;
      drv->log("warn", bad.empty() ? msg : msg + " errors" + bad);
    }

    /// 停扫描、关驱动、结束线程。驱动卡住超过 3 s 就不等了（返回 false，线程被放走）。
    bool stop() {
      auto self = shared_from_this();
      auto fut = post([self] {
        if (self->opened) {
          try { self->drv->close(); } catch (...) {}
        }
        self->opened = false;
        return true;
      });
      {
        std::lock_guard<std::mutex> lk(mu);
        scanning = false;
        quit = true;
      }
      cv.notify_all();
      bool ok = fut.wait_for(std::chrono::seconds(3)) == std::future_status::ready;
      if (th.joinable()) {
        if (ok) th.join();
        else th.detach();
      }
      return ok;
    }
  };

  enum class Got { Ok, Timeout, NotSupported, Error };

  template <class R>
  static Got wait(std::future<R>& f, int ms, R& out, std::string& err) {
    if (f.wait_for(std::chrono::milliseconds(ms)) != std::future_status::ready) {
      err = "timed out after " + std::to_string(ms) + " ms";
      return Got::Timeout;
    }
    try {
      out = f.get();
      return Got::Ok;
    } catch (const NotSupported& e) {
      err = e.what();
      return Got::NotSupported;
    } catch (const std::exception& e) {
      err = e.what();
      return Got::Error;
    } catch (...) {
      err = "unknown error";
      return Got::Error;
    }
  }

  // ---------------------------------------------------------------- 处理一条消息
  void ack(const Json& rid, const char* key = nullptr, Json val = Json()) {
    if (rid.is_null()) return;
    Json d = Json::obj({{"op", "ack"}, {"id", rid}});
    if (key) d.set(key, std::move(val));
    emit(d);
  }

  std::shared_ptr<Conn> find(const std::string& cid) {
    std::lock_guard<std::mutex> lk(conns_mu_);
    auto it = conns_.find(cid);
    return it == conns_.end() ? nullptr : it->second;
  }

  void forget(const std::string& cid, const std::shared_ptr<Conn>& c) {
    {
      std::lock_guard<std::mutex> lk(conns_mu_);
      auto it = conns_.find(cid);
      if (it != conns_.end() && it->second == c) conns_.erase(it);
    }
    if (!c->stop()) detached_ = true;
  }

  void handle(const Json& d) {
    last_rx_ = mono_ms();
    const std::string op = d["op"].as_string();
    const Json& rid = d["id"];
    const std::string cid = pystr(d["conn"]);
    auto c = find(cid);
    if (op == "ping") {
      emit(Json::obj({{"op", "pong"}, {"t", d["t"]}}));
    } else if (op == "pong") {
    } else if (op == "welcome") {
      if (d["rejected"].truthy()) std::fprintf(stderr, "[sdap] server rejected drivers: %s\n", d["rejected"].dump().c_str());
    } else if (op == "error") {
      std::fprintf(stderr, "[sdap] server error: %s\n", d["msg"].as_string().c_str());
    } else if (op == "open") {
      std::string type = pystr(d["driver"]);
      auto f = factories_.find(type);
      if (f == factories_.end()) return ack(rid, "error", "unknown driver " + type);
      if (c) forget(cid, c);
      c = std::make_shared<Conn>(*this, cid, f->second());
      c->drv->adapter_ = this;
      c->drv->conn_id_ = cid;
      c->drv->config_ = d["config"].is_object() ? d["config"] : Json::object();
      c->start();
      {
        std::lock_guard<std::mutex> lk(conns_mu_);
        conns_[cid] = c;
      }
      auto fut = c->post([c] {
        c->drv->open(c->drv->config());
        c->opened = true;
        return true;
      });
      bool done = false;
      std::string err;
      if (wait(fut, static_cast<int>(num(d["config"]["timeout_ms"], 5000)), done, err) != Got::Ok) {
        forget(cid, c);
        return ack(rid, "error", err);
      }
      ack(rid);
    } else if (op == "define") {
      if (!c) return ack(rid, "error", "connection " + cid + " is not open");
      std::vector<Tag> tags;
      for (auto& x : d["tags"].items()) {
        if (!x.is_object()) continue;
        Tag t;
        t.name = pystr(x["tag"]).empty() ? pystr(x["name"]) : pystr(x["tag"]);
        t.address = pystr(x["address"]);
        t.dtype = upper(pystr(x["dtype"]).empty() ? "BOOL" : pystr(x["dtype"]));
        t.access = pystr(x["access"]).empty() ? "r" : pystr(x["access"]);
        t.scan_ms = static_cast<int>(num(x["scan_ms"], 0));
        t.deadband = num(x["deadband"], 0);
        tags.push_back(t);
      }
      auto fut = c->post([c, tags] {                         // check_address 也在连接线程上调
        Json errs = Json::object();
        TagMap good;
        for (auto& t : tags) {
          std::string e;
          try { e = c->drv->check_address(t); } catch (const std::exception& x) { e = x.what(); }
          if (!e.empty()) errs.set(t.name, e);
        }
        for (auto& t : tags) if (!errs.has(t.name)) good[t.name] = t;
        c->drv->tags_ = good;
        std::lock_guard<std::mutex> lk(c->mu);
        c->tags = good;
        return errs;
      });
      Json errs;
      std::string err;
      if (wait(fut, 10000, errs, err) != Got::Ok) return ack(rid, "error", err);
      c->watchdog_ms = static_cast<int>(num(d["watchdog_ms"], 0));
      {
        std::lock_guard<std::mutex> lk(c->mu);
        c->safe.clear();
        for (auto& x : d["safe"].items()) if (x.is_array() && x.size() >= 2) c->safe.emplace_back(x[0].as_string(), x[1]);
      }
      ack(rid, "errors", errs);
      c->status("online");
      c->start_scan();
    } else if (op == "write") {
      Json results = Json::array();
      if (!c || !c->opened) {
        for (auto& x : d["items"].items()) results.push(Json::arr({x[0], false, "connection not open"}));
        return ack(rid, "results", results);
      }
      Items items;
      for (auto& x : d["items"].items()) items.emplace_back(x[0].as_string(), x[1]);
      TagMap tags;
      {
        std::lock_guard<std::mutex> lk(c->mu);
        tags = c->tags;
      }
      Results res, bad;
      Items todo;
      for (auto& it : items) {
        auto t = tags.find(it.first);
        if (t == tags.end() || !t->second.writable()) bad[it.first] = "unknown or read-only tag";
        else todo.push_back(it);
      }
      if (!todo.empty()) {
        auto fut = c->post([c, todo] { return c->drv->write(todo); });
        std::string err;
        Got g = wait(fut, static_cast<int>(num(d["deadline_ms"], 2000)), res, err);
        if (g != Got::Ok) for (auto& it : todo) res[it.first] = g == Got::Timeout ? "deadline exceeded" : err;
      }
      for (auto& kv : bad) res[kv.first] = kv.second;
      for (auto& it : items) {
        auto r = res.find(it.first);
        std::string e = r == res.end() ? "" : r->second;
        results.push(Json::arr({it.first, e.empty(), e}));
      }
      ack(rid, "results", results);
    } else if (op == "safe_state") {
      if (c) c->write_safe(pystr(d["reason"]).empty() ? "requested" : pystr(d["reason"]));
      ack(rid);
    } else if (op == "browse") {
      if (!c) return ack(rid, "error", "connection " + cid + " is not open");
      std::string path = pystr(d["path"]);
      auto fut = c->post([c, path] { return c->drv->browse(path); });
      Json items;
      std::string err;
      Got g = wait(fut, 10000, items, err);
      if (g == Got::Ok) ack(rid, "items", items.is_array() ? items : Json::array());
      else ack(rid, "error", g == Got::NotSupported ? "browse not supported" : err);
    } else if (op == "close") {
      if (c) forget(cid, c);
      ack(rid);
    } else {
      ack(rid, "error", "unknown op " + op);                 // 没有 id 的不认识消息：ack 什么也不发
    }
  }

  /// 适配器侧看门狗：主程序超过 watchdog_ms 没消息 → 写安全值、报 degraded；恢复后报 online。另外每秒发一次 ping。
  void watchdog() {
    int64_t last_ping = INT64_MIN;
    std::unique_lock<std::mutex> lk(wd_mu_);
    while (!wd_stop_) {
      wd_cv_.wait_for(lk, std::chrono::milliseconds(50), [this] { return wd_stop_; });
      if (wd_stop_) break;
      lk.unlock();
      int64_t now = mono_ms();
      if (last_ping == INT64_MIN || now - last_ping >= 1000) {
        last_ping = now;
        emit(Json::obj({{"op", "ping"}, {"t", now_ms()}}));
      }
      int64_t quiet = now - last_rx_.load();
      std::vector<std::shared_ptr<Conn>> cs;
      {
        std::lock_guard<std::mutex> g(conns_mu_);
        for (auto& kv : conns_) cs.push_back(kv.second);
      }
      for (auto& c : cs) {
        int wd = c->watchdog_ms;
        if (wd <= 0) continue;
        if (quiet > wd && !c->tripped) {
          c->tripped = true;
          c->write_safe("watchdog");
          c->status("degraded", "server heartbeat lost, safe values written");
        } else if (quiet <= wd && c->tripped) {
          c->tripped = false;
          c->status(c->opened ? "online" : "offline");
        }
      }
      lk.lock();
    }
  }

  void close_all(const std::string& why) {
    std::vector<std::shared_ptr<Conn>> cs;
    {
      std::lock_guard<std::mutex> lk(conns_mu_);
      for (auto& kv : conns_) cs.push_back(kv.second);
      conns_.clear();
    }
    for (auto& c : cs) {
      c->write_safe(why);
      if (!c->stop()) detached_ = true;
    }
  }

  Json hello() const {
    Json drivers = Json::array();
    for (auto& type : order_) {
      const DriverInfo& i = infos_.at(type);
      Json caps = Json::array();
      for (auto& cap : i.caps) caps.push(cap);
      drivers.push(Json::obj({{"type", i.type}, {"label", i.label.empty() ? i.type : i.label}, {"caps", caps},
                              {"config_schema", i.config_schema}, {"address_help", i.address_help}, {"tag_templates", i.tag_templates}}));
    }
    return Json::obj({{"op", "hello"},
                      {"protocol", PROTOCOL},
                      {"adapter", Json::obj({{"id", id_}, {"name", name_}, {"version", version_}, {"vendor", vendor_}, {"lang", lang_}, {"sdk", SDK_VERSION}})},
                      {"drivers", drivers}});
  }

  /// stdout 只留给协议：复制一份 fd 1 自己用，再把 fd 1 指到 stderr（用户的 printf / std::cout 都进 stderr）。
  void setup_stdio() {
    std::fflush(stdout);
#ifdef _WIN32
    int fd = _dup(_fileno(stdout));
    if (fd >= 0 && _dup2(_fileno(stderr), _fileno(stdout)) == 0) {
      _setmode(fd, _O_BINARY);
      out_ = _fdopen(fd, "wb");
    }
#else
    std::signal(SIGPIPE, SIG_IGN);
    int fd = dup(STDOUT_FILENO);
    if (fd >= 0 && dup2(STDERR_FILENO, STDOUT_FILENO) >= 0) out_ = fdopen(fd, "w");
#endif
    if (!out_) out_ = stdout;
  }

  std::string id_, name_, version_, vendor_, lang_;
  std::vector<std::string> order_;
  std::map<std::string, DriverInfo> infos_;
  std::map<std::string, std::function<std::unique_ptr<Driver>()>> factories_;
  std::mutex conns_mu_;
  std::map<std::string, std::shared_ptr<Conn>> conns_;
  std::mutex out_mu_;
  FILE* out_ = nullptr;
  std::atomic<int64_t> last_rx_{0};
  std::mutex wd_mu_;
  std::condition_variable wd_cv_;
  bool wd_stop_ = false;
  std::atomic<bool> detached_{false};
};

// =====================================================================  Driver 小工具的实现
inline void Driver::log(const std::string& level, const std::string& msg) {
  if (adapter_) adapter_->emit(Json::obj({{"op", "log"}, {"level", level}, {"msg", msg}, {"conn", conn_id_}}));
}

inline void Driver::trace(const std::string& dir, const std::vector<uint8_t>& data, const std::string& text) {
  static const char* hx = "0123456789abcdef";
  std::string h;
  for (uint8_t b : data) { h += hx[b >> 4]; h += hx[b & 15]; }
  if (adapter_) adapter_->emit(Json::obj({{"op", "trace"}, {"conn", conn_id_}, {"dir", dir}, {"t", now_ms()}, {"text", text}, {"hex", h}}));
}

inline void Driver::trace(const std::string& dir, const std::string& text) {
  if (adapter_) adapter_->emit(Json::obj({{"op", "trace"}, {"conn", conn_id_}, {"dir", dir}, {"t", now_ms()}, {"text", text}}));
}

}  // namespace sdap
