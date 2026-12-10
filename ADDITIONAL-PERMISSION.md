# Additional permission under GNU AGPL version 3 section 7

SimFactory is licensed under the GNU Affero General Public License v3.0 or later ([LICENSE](LICENSE)).
As the copyright holder, 蜂元科技（郑州）有限责任公司 (HoneyMeta Technology (Zhengzhou) Co., Ltd., "HoneyMeta") grants the
following additional permission:

> A program that runs as a separate process and interacts with SimFactory only through the SimFactory Device Adapter
> Protocol (SDAP, see `docs/adapter-protocol.md`), its HTTP/WebSocket API, or its industrial protocol endpoints
> (OPC UA, Modbus, MQTT, S7) is not a work based on SimFactory by reason of that interaction alone. You may license and
> distribute such a program under terms of your choice.

What this means in practice (a summary, not legal advice; the license texts decide):

- A **device adapter** you write with the adapter SDK (`sdk/adapter/`, Apache-2.0) and run as its own process — on the
  SimFactory server, launched by it over stdio, or on another machine dialling in over WebSocket — can stay proprietary.
  You may use vendor SDKs, DLLs and dongle-protected libraries in it under their own licenses. Those libraries never go
  into the SimFactory repository or installers.
- Copying the adapter SDK into your own project carries only the Apache-2.0 conditions.
- An **in-process driver plugin** (a Python `Driver` loaded from `<VF_HOME>/drivers/` or through the
  `simfactory.drivers` entry point) runs inside SimFactory and is a combined work: under the AGPL edition it must be
  licensed compatibly with the AGPL. If you want to keep an in-process plugin proprietary, use an adapter instead, or a
  commercial license ([COMMERCIAL-LICENSE.md](COMMERCIAL-LICENSE.md)).
- Changes to SimFactory itself are covered by the AGPL as before.

This permission may be removed from modified versions of SimFactory, as AGPL section 7 allows, but it applies to every
version HoneyMeta publishes with this file.
