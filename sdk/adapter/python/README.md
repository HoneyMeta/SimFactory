# SimFactory 设备适配器 SDK（Python）

单文件 `simfactory_adapter.py`，Apache-2.0，可以直接拷进你的工程。Python 3.8+；WebSocket 模式需要 `pip install websockets`，stdio 模式没有依赖。

```python
from simfactory_adapter import Adapter, Driver

class MyDriver(Driver):
    type = 'my_device'
    label = '我的设备'
    caps = ['read', 'write']
    config_schema = {'type': 'object', 'required': ['host'], 'properties': {'host': {'type': 'string', 'title': 'IP'}}}

    async def open(self, config): ...                 # 连设备；失败抛异常
    async def read(self, tags): return {}             # {点名: 值} 或 {点名: (值, 质量, 设备时间戳 ms)}
    async def write(self, items): return {}           # {点名: '' 或错误说明}
    async def close(self): ...

Adapter('my-adapter', '我的适配器', '1.0.0').add(MyDriver).run()
```

运行方式：

- **stdio**：在 SimFactory"设备接入 → 适配器"里登记命令行（例如 `python my_adapter.py`），由主程序拉起、崩了自动重启。
- **WebSocket**：`python my_adapter.py --server ws://服务器:8800/api/adapter/v1 --token vf_xxx`（令牌范围选"设备适配器"）。
  适配器可以在另一台机器上，例如装了厂商软件和加密狗的那台 Windows。

写完先跑一致性检查（在 SimFactory 目录）：

    python -m vfactory devio conformance --cmd "python my_adapter.py"

完整例子：`../examples/sim-bench/sim_feeder_adapter.py`（纯软件的模拟供料站）。协议说明：`docs/adapter-protocol.md`。
