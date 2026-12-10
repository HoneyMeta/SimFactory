// Copyright 2026 蜂元科技（郑州）有限责任公司
// SPDX-License-Identifier: Apache-2.0
//
// sim-bench（C++ 版）：纯软件的“模拟供料站”适配器，和 Python 版 examples/sim-bench/sim_feeder_adapter.py 行为一致。
// 不连任何真实设备，演示和对照着写自己的适配器用。只有 stdio 模式（由 SimFactory 拉起）。
//
// 供料站：料仓（magazine 件）、推料气缸（PUSH 伸出，0.8 s 到位；松开 0.6 s 缩回）、两个磁性开关（EXTENDED / RETRACTED）、
// 出料位光电（PART_AT_END）、料仓空（MAG_EMPTY）、计数（COUNT）、指示灯（LAMP）。取走出料位的件：写 TAKE 上升沿。
// 料仓空 refill_s 秒后自动补满。
//
//     clang++ -std=c++17 -Wall -O2 -pthread examples/sim_feeder.cpp -o sim_feeder
//     ./sim_feeder                    （stdin / stdout 走 SDAP v1）

#include "../simfactory_adapter.hpp"

namespace {

struct Point {
  const char* address;
  const char* dtype;
  const char* access;
  const char* label;
};

const Point kPoints[] = {
    {"PUSH", "BOOL", "w", "推料气缸伸出"},
    {"LAMP", "BOOL", "w", "指示灯"},
    {"TAKE", "BOOL", "w", "取走出料位的件（上升沿）"},
    {"EXTENDED", "BOOL", "r", "气缸伸出到位"},
    {"RETRACTED", "BOOL", "r", "气缸缩回到位"},
    {"PART_AT_END", "BOOL", "r", "出料位有件"},
    {"MAG_EMPTY", "BOOL", "r", "料仓空"},
    {"MAG_COUNT", "INT", "r", "料仓件数"},
    {"COUNT", "DINT", "r", "累计推出件数"},
    {"LAMP_FB", "BOOL", "r", "指示灯反馈"},
};

const Point* find_point(const std::string& address) {
  for (auto& p : kPoints)
    if (address == p.address) return &p;
  return nullptr;
}

double seconds() { return sdap::mono_ms() / 1000.0; }

/// 供料站的物理模型（20 ms 一步）。
class Feeder {
 public:
  Feeder(int magazine, double speed, double refill_s) : cap_(magazine), mag_(magazine), speed_(speed), refill_s_(refill_s) {}

  std::map<std::string, bool> cmd{{"PUSH", false}, {"LAMP", false}, {"TAKE", false}};

  void step(double dt) {
    dt *= speed_;
    if (cmd["PUSH"]) {
      x_ = std::min(1.0, x_ + dt / 0.8);
    } else {
      x_ = std::max(0.0, x_ - dt / 0.6);
      if (x_ <= 0.0) pushed_this_stroke_ = false;
    }
    if (x_ >= 1.0 && !pushed_this_stroke_ && mag_ > 0 && !at_end_) {
      --mag_;
      at_end_ = true;
      ++count_;
      pushed_this_stroke_ = true;
    }
    bool take = cmd["TAKE"];
    if (take && !prev_take_) at_end_ = false;
    prev_take_ = take;
    if (mag_ == 0) {
      if (empty_since_ < 0) empty_since_ = seconds();
      if (seconds() - empty_since_ >= refill_s_) {
        mag_ = cap_;
        empty_since_ = -1;
      }
    } else {
      empty_since_ = -1;
    }
  }

  std::map<std::string, sdap::Json> values() {
    return {{"EXTENDED", x_ >= 1.0}, {"RETRACTED", x_ <= 0.0}, {"PART_AT_END", at_end_}, {"MAG_EMPTY", mag_ == 0},
            {"MAG_COUNT", mag_},     {"COUNT", count_},         {"LAMP_FB", cmd["LAMP"]}, {"PUSH", cmd["PUSH"]},
            {"LAMP", cmd["LAMP"]},   {"TAKE", cmd["TAKE"]}};
  }

 private:
  int cap_, mag_, count_ = 0;
  double speed_, refill_s_;
  double x_ = 0.0;                                           // 气缸行程 0 = 缩回，1 = 伸出
  bool at_end_ = false, pushed_this_stroke_ = false, prev_take_ = false;
  double empty_since_ = -1;
};

class SimFeeder : public sdap::Driver {
 public:
  static sdap::DriverInfo info() {
    using sdap::Json;
    sdap::DriverInfo i;
    i.type = "sim_feeder";
    i.label = "模拟供料站（sim-bench，纯软件）";
    i.caps = {"read", "write", "browse", "trace"};
    i.config_schema = Json::obj({
        {"type", "object"},
        {"properties", Json::obj({
             {"magazine", Json::obj({{"type", "integer"}, {"title", "料仓容量"}, {"default", 8}, {"minimum", 1}})},
             {"speed", Json::obj({{"type", "number"}, {"title", "动作快慢倍数"}, {"default", 1.0}})},
             {"refill_s", Json::obj({{"type", "number"}, {"title", "料仓空后自动补料 (s)"}, {"default", 10.0}})},
             {"fail_open", Json::obj({{"type", "boolean"}, {"title", "模拟连不上（测试用）"}, {"default", false}})},
         })},
    });
    i.address_help = "点名即地址：";
    for (auto& p : kPoints) {
      if (&p != kPoints) i.address_help += "、";
      i.address_help += p.address;
      i.tag_templates.push(sdap::tag_template(p.address, p.dtype, p.access, p.label));
    }
    return i;
  }

  ~SimFeeder() override { stop_thread(); }

  void open(const sdap::Json& config) override {
    if (config["fail_open"].truthy()) throw std::runtime_error("ConnectionError: simulated: device not reachable");
    stop_thread();
    model_ = std::make_unique<Feeder>(static_cast<int>(sdap::num(config["magazine"], 8)), sdap::num(config["speed"], 1.0),
                                      sdap::num(config["refill_s"], 10.0));
    running_ = true;
    thread_ = std::thread([this] {
      double last = seconds();
      while (running_) {
        std::this_thread::sleep_for(std::chrono::milliseconds(20));
        double now = seconds();
        std::lock_guard<std::mutex> lk(mu_);
        model_->step(now - last);
        last = now;
      }
    });
  }

  std::string check_address(const sdap::Tag& tag) override {
    std::string a = sdap::upper(sdap::trim(tag.address));
    const Point* p = find_point(a);
    if (!p) {
      std::string all;
      for (auto& q : kPoints) all += (all.empty() ? "" : ", ") + std::string(q.address);
      return "unknown address " + tag.address + " (use one of " + all + ")";
    }
    if (tag.writable() && std::string(p->access).find('w') == std::string::npos) return a + " is read-only";
    return "";
  }

  sdap::Values read(const sdap::TagMap& tags) override {
    std::map<std::string, sdap::Json> v;
    {
      std::lock_guard<std::mutex> lk(mu_);
      v = model_->values();
    }
    sdap::Values out;
    for (auto& [name, tag] : tags) out[name] = v[sdap::upper(sdap::trim(tag.address))];
    return out;
  }

  sdap::Results write(const sdap::Items& items) override {
    sdap::Results out;
    for (auto& [name, value] : items) {
      std::string a = sdap::upper(sdap::trim(tags().at(name).address));
      bool b = value.truthy();
      {
        std::lock_guard<std::mutex> lk(mu_);
        model_->cmd[a] = b;
      }
      std::string raw = a + "=" + (b ? "1" : "0");
      trace("tx", std::vector<uint8_t>(raw.begin(), raw.end()), "write " + a + " = " + (b ? "true" : "false"));
      out[name] = "";
    }
    return out;
  }

  sdap::Json browse(const std::string&) override {
    sdap::Json items = sdap::Json::array();
    for (auto& p : kPoints) items.push(sdap::tag_template(p.address, p.dtype, p.access, p.label));
    return items;
  }

  void close() override { stop_thread(); }

 private:
  void stop_thread() {
    running_ = false;
    if (thread_.joinable()) thread_.join();
  }

  std::mutex mu_;
  std::unique_ptr<Feeder> model_;
  std::thread thread_;
  std::atomic<bool> running_{false};
};

}  // namespace

int main(int argc, char** argv) {
  return sdap::Adapter("sim-bench-cpp", "SimFactory 模拟实训台适配器（C++）", "1.0.0", "SimFactory").add<SimFeeder>().run(argc, argv);
}
