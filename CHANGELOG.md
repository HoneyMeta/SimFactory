# Changelog

## 5.2.0 (2026-11-23)

### Renamed: HoneyFactory is now SimFactory (智能仿真工厂)

SimFactory was formerly called **HoneyFactory** (蜂元虚拟工厂). The new name says what the product does: it is a plant
simulator. Chinese: 智能仿真工厂. The copyright holder and licensor are the same: 蜂元科技（郑州）有限责任公司 (HoneyMeta
Technology (Zhengzhou) Co., Ltd.), dev@honeymeta.com.

- Repository: https://github.com/HoneyMeta/SimFactory.
- README (en/zh), docs, NOTICE, COMMERCIAL-LICENSE, CLA, CONTRIBUTING, SECURITY and THIRD-PARTY-NOTICES.
- UI: the page titles, login page, sidebar and the Chinese wordmark images (`web/public/brand/logo-light.png` and
  `logo-dark.png`). Help, tour, course and AI assistant texts, both web catalogues, the backend catalogue, and the
  Chinese source strings that name the product. Generic uses of "virtual factory" (虚拟工厂) are unchanged.
- Docker:
  - The image is `ghcr.io/honeymeta/simfactory` (local build `simfactory:local`).
  - The Compose project is `simfactory`, so containers are named `simfactory-factory-1` and so on.
  - The image variable is `SIMFACTORY_IMAGE` (was `HONEYFACTORY_IMAGE`).
  - The service names `factory` and `factory-test` are unchanged.
- Desktop client: the product name is SimFactory. This covers the window title, tray, Start-menu and desktop
  shortcuts, and the Apps & features entry. The installer is `SimFactory-Setup-<version>.exe` and the portable build is
  `SimFactory-Portable-<version>.zip`.
- OPC UA server application name: `SimFactory OPC UA Server (HoneyMeta)`.
- The operations console TOTP issuer is `SimFactory Ops`. This applies to new enrolments only; existing authenticator
  entries keep working.
- The sister MOM/MES product HoneyMOM is now **SmartMOM** (智能 MOM, https://github.com/HoneyMeta/SmartMOM). This
  changes:
  - links and texts;
  - the IT-layer MES node of the demo plant (`plants/foundry-housing.yaml`, `templates/showcase.yaml`) and its
    translations;
  - the example address in the flow catalogue.

### Kept unchanged for compatibility

These identifiers keep their old names on purpose. Existing installations, scripts, clients and MES integrations need
no change.

| Kept | Why |
|---|---|
| Python package `vfactory`, `python -m vfactory ...` | scripts, services, Docker commands and imports |
| Teaching MES: package `vfmes`, name 蜂元教学 MES / Teaching MES | a separate product inside SimFactory; not part of this rename |
| Environment variables `VF_*` (and `HM_*` set by the teaching MES sidecar) | existing deployments and services |
| Data directories `%LOCALAPPDATA%\HoneyVF`, `%LOCALAPPDATA%\HoneyVF-dev`, `VF_HOME` contents, database file names | the upgraded client and server find their existing data |
| Desktop `appId` `com.honeymeta.vfactory` | same uninstall entry, so upgrades and auto-updates install over the old client. An upgraded client stays in its old install folder; new installs go to `...\Programs\SimFactory` |
| Desktop executable `HoneyVF.exe`, ProgIDs `HoneyVF.Homework` / `HoneyVF.Plant`, package name `honeyvf-desktop` (electron-updater cache folder) | existing file associations, shortcuts and the update cache keep pointing at the right program |
| URL scheme `vfactory://`, file extensions `.vfhw`, `.vfplant`, `.vflic` | files and links already handed out |
| Browser storage keys (`vf_lang`, other `vf_*`) | users keep their settings |
| MQTT topics `vfactory/<plant>/...`, `vfactory/<plant>/_mes/part|event`, `vda5050/...`, and the VDA 5050 `manufacturer` value `VirtualFactory` | MES integrations and recorded datasets subscribe to them |
| OPC UA endpoint path `/vfactory/`, namespace URI `http://honeymeta.cn/vfactory`, root folder `VirtualFactory` and all NodeIds | clients resolve and browse by these |
| Point value `Identification/Manufacturer` = `VirtualFactory` | data value that clients may store or compare |
| PLCopen XML vendor namespace `http://honeymeta.cn/vfactory/ld`; delivery package format name `蜂元交付包 点表格式 v1` | exchanged file formats |
| Teaching-MES data source name `虚拟工厂（示范工厂）` stored in existing databases | still translated; new databases use `智能仿真工厂（示范工厂）` |

Docker volumes of a pre-release Compose test live under the old project name (`honeyfactory_vf-data`). To keep
using them, run `docker compose -p honeyfactory ...`, or copy the volume into `simfactory_vf-data`.

### Docs

- README (en/zh): screenshots of the English UI (workbench 3D, floor plan, soft PLC, signals, teaching, run report).
