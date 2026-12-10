# Commercial license

SimFactory is dual-licensed:

1. **GNU Affero General Public License v3.0 or later (AGPL-3.0-or-later)**, the full text is in [LICENSE](LICENSE).
   Free of charge. Use it, study it, change it and share it under the AGPL's conditions.
2. **A commercial license from 蜂元科技（郑州）有限责任公司 (HoneyMeta Technology (Zhengzhou) Co., Ltd.,
   "HoneyMeta")**, for organisations that cannot or do not want to meet the AGPL's
   conditions, or that want a support agreement.

Both cover the same code in this repository, including the modeling workbench, the protocol servers, the soft PLC,
the teaching features, the AI features, the teaching MES (`vfmes/`) and the Windows desktop client.

**SimFactory Training Edition** (智能仿真工厂 实训版) is a separate, closed-source add-on from HoneyMeta for vocational
training: the virtual training bench, classroom benches (bench table, queue, teacher board, virtual-first gate) and
the wiring check. It is not in this repository, plugs into the extension points of the open core
(`vfactory/plugins.py`) and is activated with a HoneyMeta Cloud account. Ask us for a quote.

## When the AGPL is enough

You do not need a commercial license if you can comply with the AGPL. In practice that covers, for example:

- running an unmodified SimFactory in your own school, lab, training centre or plant;
- modifying SimFactory and offering the source code of your modified version to everyone who uses it over a network
  (AGPL section 13), under the AGPL;
- evaluation, teaching and research, including courses where students use a SimFactory server.

- connecting your own or vendor-specific equipment through a **device adapter**: an adapter that runs as a separate
  process and talks to SimFactory only through the Device Adapter Protocol (or the HTTP/WebSocket API, or OPC UA /
  Modbus / MQTT / S7) can stay proprietary and may use vendor SDKs under their own licenses — see
  [ADDITIONAL-PERMISSION.md](ADDITIONAL-PERMISSION.md). The adapter SDK in `sdk/adapter/` is Apache-2.0.

This page is a summary, not legal advice. The license text decides.

## When you need a commercial license

You need a commercial license if you want to do any of the following without the AGPL's obligations:

- ship SimFactory, or a product that contains or is derived from it (for example a training system, a
  commissioning test bench or a digital-twin product), to customers without releasing your changes and your combined
  work under the AGPL;
- offer SimFactory or a modified version as a hosted service (SaaS, an online teaching platform, a hosted virtual
  commissioning service) without offering the corresponding source code to its users;
- keep modifications or in-process integrations (for example device models, plant templates, course packs, or driver
  plugins loaded into the SimFactory process) proprietary while they are combined with SimFactory;
- use SimFactory in an organisation whose policy does not allow AGPL software.

## What the commercial license includes

- The right to use, modify and distribute SimFactory under terms without AGPL obligations, for the scope agreed in
  the contract (number of sites, seats, classrooms or end customers, OEM or hosted use).
- Support and maintenance: issue handling with agreed response times (SLA), security fixes and upgrade help.
- Optional services: modeling of your plant or production line, course and lab design, MES/SCADA virtual
  commissioning, integration with SmartMOM, training and custom development.

Prices depend on the scope. Ask us for a quote.

## Contact

- E-mail: dev@honeymeta.com
- Website: https://www.honeymeta.com

Please tell us your organisation, how you plan to use SimFactory (teaching, own plants, product, hosted service),
the number of sites, seats or deployments, and the support level you need.

## Contributions

Contributions are accepted under the [Contributor License Agreement](CLA.md), which allows HoneyMeta to include them
in both the AGPL and the commercial editions. See [CONTRIBUTING.md](CONTRIBUTING.md).
