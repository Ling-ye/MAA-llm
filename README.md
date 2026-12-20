# MAA-llm

明日方舟和少前 2 使用独立 MuMu，终末地日常使用官方云网页。三个助手从固定 Git 提交构建。源码位置、构建命令和云端单步调用见[源码与云端运行](docs/SOURCE-CLOUD.md)。

**当前定位：固定版本的实验性集成。默认只预览，新副本禁止直接执行游戏。尚未验证三款游戏从冷启动到完成退出的全程无人值守链路。**

本项目与游戏发行商及上游项目没有官方隶属关系；仓库不包含游戏、模拟器、第三方二进制、账号配置或运行数据。

[开始使用](docs/GETTING_STARTED.md) · [Daily Automation 运行框架](docs/DAILY-AUTOMATION.md) · [MuMu 路由与固定清单](docs/MUMU-DAILY.md) · [运行说明](docs/RUNBOOK.md) · [支持与验证边界](docs/VALIDATION.md) · [中断恢复](docs/RECOVERY.md) · [安全与隐私](SECURITY.md)

《云·蓝色星原》有独立的家园、领奖和大世界探索入口。先用 `python scripts/azur_workflow.py plan` 查看阶段，`status` 查看历史回执和稀有奇波暂停记录。[蓝原模块、部署与命令](docs/AZUR.md)

## 可以做什么

| 游戏 | 提供的入口 | 必须知道的限制 |
| --- | --- | --- |
| 明日方舟 | MuMu ADB；基础奖励、公招、基建、信用购买、领奖 | 已验证过监督锁屏会话，不保证每次成功。TL-9 已结束，未授权替关时只跳过战斗，不自动换关 |
| 少女前线 2 | 独立 MuMu，v2.8.6 监督 ADB、共享账本及完整性验收；日活、突破、活动层、免费日箱/周箱、班组、派遣/调度、指定活动 | 已验证过监督 ADB 和锁屏启动、取帧及正常收尾；未验收全套无人值守。旧 PC 入口固定 v2.8.4，不自动使用 |
| 明日方舟：终末地 | MaaEnd 源码、CloudWeb、分阶段云端任务和逐项验收 | 已在真实云会话验证单项领奖。完整范围和上游控制器缺口见源码运行说明 |
| 云·蓝色星原 | MaaFramework 取帧、云端启动、跨图传送、奇波寻路、属性轮盘和逐点验收 | 奇波属于持续探索进度。攻略坐标需要和实机机关核对，整图完成度以地区面板或村内逐点回执为准 |

具体范围以脚本、[运行说明](docs/RUNBOOK.md)和[终末地补充任务](docs/ENDFIELD-EXTRAS.md)为准。环境监测、物资调度、仓储转交分别记账；100 活跃不能替代所有阶段完成。

## 工作方式

~~~mermaid
flowchart LR
    A[只读状态与计划] --> B[当前用户授权与实时画面审核]
    B --> C[提交前写入独占账本]
    C --> D[执行受限任务]
    D --> E[核验回调、哈希与实际结果]
    E --> F[全部完成后关闭对应程序]
    D --> G[结果未知：停止并保留证据]
    E --> G
~~~

LLM 可以读取技能、解释状态并协助看图；执行仍经过确定性的版本、资源范围和防重门禁。仓库没有内置模型客户端，不要求提供模型 API Key，也不会自动选择模型或把截图上传到云端。使用外部助手时，请另行确认其文件和图像访问方式。

## 快速开始

需要 Git、Python 3.12 和 Windows PowerShell。预览、初始化和离线测试只用 Python 标准库，无需额外 pip 包。

~~~powershell
git clone https://github.com/Ling-ye/MAA-llm.git
cd MAA-llm

python --version
python -m unittest discover -s tests -v
python scripts/daily.py plan
python scripts/daily.py status
~~~

以上命令只检查、预览或运行离线测试，不启动游戏。初始化本地配置：

~~~powershell
python scripts/bootstrap.py init --execute
~~~

它只创建缺失的 config.local 文件，不覆盖已有配置。随后按 [入门步骤](docs/GETTING_STARTED.md)配置自己的路径、固定版本和执行开关；先运行预览，再阅读对应游戏的执行前提。

固定源码使用 `python scripts/maa_source.py fetch --game <游戏>` 获取。`check` 核对构建产物，`list` 列出实际源码接口。

## 使用操作技能

| 技能 | 文件 |
| --- | --- |
| maa-daily-automation | [统一运行框架技能](.agents/skills/maa-daily-automation/SKILL.md) |
| maa-arknights | [明日方舟技能](.agents/skills/maa-arknights/SKILL.md) |
| maa-gf2 | [少女前线 2 技能](.agents/skills/maa-gf2/SKILL.md) |
| maa-endfield | [终末地技能](.agents/skills/maa-endfield/SKILL.md) |

让支持本地技能的助手读取对应 SKILL.md，或直接按文档使用命令行。技能通过相对路径引用本仓库脚本，需要保留完整目录；本仓库不保证所有助手都会自动发现或安装技能。发布这些技能不代表授权助手操作你的账号。

## 目录

| 路径 | 用途 |
| --- | --- |
| README.md | 项目入口与能力边界 |
| docs/ | 入门、运行、恢复、验证说明；[文档导航](docs/README.md) |
| .agents/skills/ | 三个游戏技能和一个统一编排技能 |
| config.example/ | 可分享的配置模板；执行默认关闭 |
| policies/ | 固定版本、任务策略及完整性哈希 |
| scripts/ | 启动、受限任务、账本、审计、下载和收尾入口 |
| tests/ | 不连接游戏的回归测试 |
| LICENSES/ | 第三方许可文本；来源见 [NOTICE.md](NOTICE.md) |

scripts/ 是唯一需要维护的源码。旧命令保持兼容；可设置 MAA_RUNTIME_ROOT 指向既有数据目录，让 Git 工作区直接使用同一套锁、账本和证据。私人配置与数据不可上传或删除来重试。迁移前按 [运行框架](docs/DAILY-AUTOMATION.md) 做只读校对。

## 执行前请理解

- 游戏日按北京时间 04:00 切换；同一账号只使用一个运行副本。空账本不代表当天未执行。
- 版本、资源哈希或画面不符即停止；不能删版本检查来“适配”新版。
- PNG 格式、哈希和回调成功不能证明画面语义正确。实际奖励、材料和资源消耗仍需监督核验。
- 禁止付费货币补充、体力/理智药、双倍许可、抽卡、拆解及废弃基质；允许的公招加急、无人机、信用购物等另有明确范围。
- 任务可能误识别、超时或部分完成；不承诺账号安全、零损失或运营商允许自动化。使用前自行查阅适用服务条款。
- [四款游戏按内存分组](docs/SCHEDULED-DAILY.md#按内存启动)，同一游戏的操作仍依次执行。daily_pipeline 分游戏记录基础阶段。部分失败不能当作完整成功。

详见 [安全与隐私](SECURITY.md)。贡献代码请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)，保持离线测试和原有防重约束。

## 许可证

本仓库以 **GNU AGPL v3** 发布，见 [LICENSE](LICENSE)。第三方派生配置和运行依赖的来源、版本与许可单独列于 [NOTICE.md](NOTICE.md)；其中 MaaGF2Exilium 使用 MIT，MaaFramework 使用 LGPL v3。游戏资源、名称与商标的权利不因本项目开源而转移。

## 监督入口

MuMu 使用 `scripts/mumu_daily.py`，先查计划与状态，再按 [MuMu 固定清单](docs/MUMU-DAILY.md) 和 [证据命令](docs/MUMU-EVIDENCE.md) 审核预约和结果；账本不执行游戏输入。

以下为既有独立入口，不代表 MuMu 自动执行：


少前2四组见 [商城、班组、调度室与本期活动](docs/GF2-SUPERVISED-DAILY.md)，谷地三仓见 [监督转交](docs/ENDFIELD-VALLEY-TRANSFER.md)。这些入口默认输出离线计划，--execute 明确拒绝；监督者实际操作前预约，之后凭新证据记账。不能把历史人工成功表述为脚本自动执行成功，也不能用空克隆重跑。

python scripts/gf2_daily_additions_audit.py 与 python scripts/endfield_valley_transfer.py --status 只读核验独立账本；旧综合审计不自动接纳新监督记录。
