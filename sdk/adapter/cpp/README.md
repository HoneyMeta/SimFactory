<!--
Copyright 2026 蜂元科技（郑州）有限责任公司
SPDX-License-Identifier: Apache-2.0
-->
# SimFactory 适配器 SDK（C++）

`simfactory_adapter.hpp` 一个头文件，C++17，不依赖第三方库（自带一个够用的小 JSON）。给只能用 C/C++ 调厂商库的场景用。

**只有 stdio 模式，不含 WebSocket**：适配器由 SimFactory 拉起，stdin / stdout 每行一个 JSON。适配器需要从别的机器拨入时，请用 Python、C# 或 Node 版 SDK。

SDK 做的事和 Python 版一样：hello、应答、按 scan_ms 轮询并只报变化（每 5 s 补一次全量）、写入截止时间、心跳、适配器侧看门狗（主程序没消息就写安全值并报 degraded）、设备断线重连、stdin 关闭时写安全值后退出。

## 写一个驱动

```cpp
#include "simfactory_adapter.hpp"

class MyDriver : public sdap::Driver {
 public:
  static sdap::DriverInfo info() {
    sdap::DriverInfo i;
    i.type = "my_device";                                    // 小写字母、数字、_ . -
    i.label = "我的设备";
    i.tag_templates.push(sdap::tag_template("R1", "INT", "r", "寄存器 1"));
    return i;
  }
  void open(const sdap::Json& config) override { /* 连设备；失败抛异常，SDK 按 1/2/5/10 s 重试 */ }
  sdap::Values read(const sdap::TagMap& tags) override { /* out[点名] = 值; 或 sdap::Reading(值, "bad") */ return {}; }
  sdap::Results write(const sdap::Items& items) override { /* out[点名] = "" 或错误说明 */ return {}; }
  void close() override {}
};

int main(int argc, char** argv) { return sdap::Adapter("my-adapter", "我的适配器").add<MyDriver>().run(argc, argv); }
```

SDK 给每条连接开一个专用线程，驱动方法都在这个线程上调用：同一连接不会并发，厂商库的句柄只在一个线程里用。启动时 SDK 把 fd 1 转到 stderr，`printf` / `std::cout` 打的日志不会混进协议。

## 编译

```bash
clang++ -std=c++17 -Wall -O2 -pthread examples/sim_feeder.cpp -o sim_feeder      # 或 g++
# 或者 CMake（MSVC 也行，CMakeLists 里已经加了 /utf-8）
cmake -S . -B build && cmake --build build --config Release
```

## 运行和自测

在 SimFactory 的“设备接入 → 适配器”里登记可执行文件的路径，由 SimFactory 拉起。一致性检查（在 SimFactory 源码目录里）：

```bash
python -m vfactory devio conformance --cmd "sdk/adapter/cpp/build/sim_feeder"
```

许可：Apache-2.0（见上一级目录的 LICENSE）。
