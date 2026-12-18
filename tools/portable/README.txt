SimFactory {version} - portable for Windows (64-bit)
=====================================================

1. Unzip this folder anywhere you can write to, for example the Desktop or D:\SimFactory.
   No installation, no administrator rights and no Python are needed.
2. Double-click start.cmd. The browser opens http://localhost:8800 when the server is ready
   (the first start takes about half a minute).
3. Sign in with a demo account: admin / honey123 (also engineer and guest, same password;
   the demo class has the teacher demo_teacher / teach123 and the students demo_s01 ... demo_s06 / 123456).
   After signing in, the welcome page leads to the demo plant and the PLC courses.
4. Close the start.cmd window to stop SimFactory.

Your plants, users and logs are kept in the data folder next to start.cmd. To back up or move
SimFactory, copy the whole folder. To update, unzip the new version and copy the old data folder
into it.

The web UI only listens on this PC. OPC UA (port 4840), Modbus TCP (5020) and MQTT (1883) listen on
the network, so Windows may ask whether Python may use the network: choose Allow if other PCs or
your own MES / SCADA tools on other machines should connect, Cancel keeps it to this PC.
If a port is taken: start.cmd --opcua 4841 --modbus 1502 --mqtt 1884

For a classroom or shared server, run SimFactory with Docker or "python -m vfactory serve" and
create your own administrator instead of the demo accounts:
https://github.com/HoneyMeta/SimFactory

License: AGPL-3.0 with additional permissions (LICENSE, ADDITIONAL-PERMISSION.md); third-party
components: THIRD-PARTY-NOTICES.md. The bundled Python is the official embeddable package from
python.org (runtime\LICENSE.txt).


SimFactory 智能仿真工厂 {version}（Windows 64 位免安装版）
=====================================================

1. 把整个文件夹解压到有写权限的地方，比如桌面或 D:\SimFactory。
   不用安装，不需要管理员权限，电脑上也不用装 Python。
2. 双击 start.cmd。服务准备好后浏览器自动打开 http://localhost:8800（第一次启动约半分钟）。
3. 用演示账号登录：admin / honey123（还有 engineer、guest，密码相同；演示班级有老师 demo_teacher / teach123、
   学员 demo_s01 … demo_s06 / 123456）。
   登录后在欢迎页可以打开演示工厂和 PLC 课程。
4. 关掉 start.cmd 的窗口就停止运行。

工厂、用户和日志都在 start.cmd 旁边的 data 文件夹里。备份或搬到别的电脑：复制整个文件夹。
升级：解压新版本，把旧的 data 文件夹复制进去。

网页只在本机能打开。OPC UA（4840 端口）、Modbus TCP（5020）、MQTT（1883）对网络开放，Windows 可能
询问是否允许 Python 访问网络：要让别的电脑或其他机器上的 MES / SCADA 连进来就选“允许”，选“取消”
就只在本机用。端口被占用时：start.cmd --opcua 4841 --modbus 1502 --mqtt 1884

机房或多人共用的服务器请用 Docker 或 “python -m vfactory serve” 部署，自己建管理员，不要用演示账号：
https://github.com/HoneyMeta/SimFactory

许可：AGPL-3.0 加附加许可（LICENSE、ADDITIONAL-PERMISSION.md）；第三方组件见 THIRD-PARTY-NOTICES.md。
自带的 Python 是 python.org 官方嵌入版（runtime\LICENSE.txt）。
