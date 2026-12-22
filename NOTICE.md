# 来源与许可

本项目可独立授权的原创脚本、技能、文档、测试和配置采用 [MITNC-1.0](LICENSE)。此前按 AGPL-3.0-only 发布的版本保留原授权。本项目不是游戏发行商或下列上游项目的官方产品。

## 许可范围

- `policies/` 中基于 MaaAssistantArknights 或 MaaEnd 资源改编的配置，以及 `scripts/` 中源自这些项目的 `pipeline_override` 等派生内容，沿用 [AGPL v3](LICENSES/AGPL-3.0-only.txt)。当 AGPL 要求某项组合作品整体采用该协议时，该组合作品按 AGPL 提供。MITNC 的排除条款不适用于这些内容。
- MaaGF2Exilium 派生部分保留 [MaaXYZ 的 MIT 许可](LICENSES/MaaGF2Exilium-MIT.txt)。外部程序、SDK、游戏素材和商标不在本项目的 MITNC 授权范围内。

## 上游来源

| 来源 | 对应版本 | 在本项目中的关系 | 许可 |
| --- | --- | --- | --- |
| [MaaAssistantArknights](https://github.com/MaaAssistantArknights/MaaAssistantArknights) | v6.22.0 | 明日方舟运行依赖；任务名、参数及受限配置依据该版本接口 | [AGPL v3](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.22.0/LICENSE) |
| [MaaGF2Exilium](https://github.com/DarkLingYun/MaaGF2Exilium) | v2.8.4 / v2.8.6 | 旧执行适配器基于 v2.8.4；新增监督账本审阅 v2.8.6 资源指纹，不调用其混合队列 | [MIT](LICENSES/MaaGF2Exilium-MIT.txt)，Copyright (c) 2024 MaaXYZ |
| [MaaEnd](https://github.com/MaaEnd/MaaEnd) | v3.1.0 | 终末地运行依赖；任务计划、节点和 pipeline 覆盖基于该版本资源 | [AGPL v3](https://github.com/MaaEnd/MaaEnd/blob/v3.1.0/LICENSE) |
| [MaaFramework](https://github.com/MaaXYZ/MaaFramework) | v5.16.1（终末地要求） | SDK/API 运行依赖；少前 2 使用其对应 release 自带环境 | [LGPL v3](https://github.com/MaaXYZ/MaaFramework/blob/v5.16.1/LICENSE.md) |

policies/ 中的任务计划、允许节点和完整性记录，以及 scripts/ 中构造的 pipeline_override，包含对上述接口和资源的引用或派生改动。主要改动为限制消费范围、拆分阶段、阻断危险回退、增加账本与人工证据核验；不代表上游认可这些修改。少前 2 派生部分保留 MIT 版权与许可全文；对第三方原有权利不作变更。

## 分发范围

云蓝原适配在运行时使用外部 AZP fork 的 CloudShell 和轮盘识别，以及 AzurAssistant 的地图特征、节点模板和 ok-ap 的领取回执模板。这些第三方二进制和图像保存在本地工具目录。游戏内探索徽标使用奇波联盟 BWIKI 展示的元素图像作参考。仓库保留资源版本、校验值和测量得到的路线坐标。[AzurAssistant](https://github.com/1848639272/AzurAssistant) · [ok-ap](https://github.com/longer-sausage/ok-ap) · [奇波联盟 BWIKI](https://wiki.biligame.com/ap/%E5%A5%87%E6%B3%A2%E4%B8%80%E8%A7%88) · [攻略录像](https://www.bilibili.com/video/BV1PsymzqEe1/) · [社区互动地图](https://ap-map.csxylic.com/)

仓库仅分发源代码、配置模板、文档和离线测试，不包含第三方 EXE/DLL、SDK 安装包、字体、模型、游戏素材、截图或账号数据。下载器从上游官方 release 获取独立软件包，不重新托管或修改下载包。下载后的依赖、其附带组件及素材仍受各自许可证约束，重新分发前应检查相应包内声明与源码提供义务。

AGPL v3 对修改、分发以及通过网络与用户交互的修改版本设有义务；请阅读完整条款。MaaFramework 的 LGPL 不自动授予其他组件的权利。游戏名称、商标、客户端及素材归各自权利人所有；代码许可不代表获得游戏运营方对自动化行为的许可。
