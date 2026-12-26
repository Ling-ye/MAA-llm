# 运行说明

活动结束、回响自选、监测传送失败或跨日种子订单，请先看[恢复入口与芯片组轮换](DAILY-RECOVERY.md)。

查看[三款游戏的补充任务](DAILY-COVERAGE.md)，按页面核验方舟周剿灭和会客室、少前 2 周期与活动、终末地周常和调度券余量。补充项与基础日常分开汇报。

终末地按需[大世界探索与锁屏实测](ENDFIELD-EXPLORATION.md)使用独立点位账本。探索与每日任务互斥，不修改定时清单。

## 游戏任务的最终汇报

只要用户要求 AI 运行游戏执行任务，结论必须使用五列 Markdown 表格。所有游戏的定时、临时、单项、补跑和中断都适用。每款游戏单独列出本次要求的每项任务。部分完成时同时写清已完成和未完成内容，未完成要注明原因。无内容填「—」。未核实不写成成功，未退出不写成已退出。

| 说明执行项 | 执行具体内容 | 完成项 | 未完成项 | 未完成原因 |
| --- | --- | --- | --- | --- |

蓝原消耗体力的副本领奖后，另列「奇波因子突变」。明确发生时醒目标明，弹窗需要选择时保留现场，不代选。未观察到明确结果写「未确认」。

定时任务按[审核记录](SCHEDULED-DAILY.md)提供逐项结果，交付返回的表格。若游戏仍在运行、失败或暂停，直接按上表报告本次进展，不补记退出。临时执行也可将同样的 checklist 数组从标准输入传给 `python -X utf8 scripts/game_report.py`，它只排版，不触发游戏或改写账本。

当前分支的三助手构建、云终末地日常和实测边界见[源码与云端运行](SOURCE-CLOUD.md)。以下 MuMu 终末地及显式 PC 命令仅供旧账本排查。

## 云蓝原跨会话续跑

开箱、解谜、挑战和收集使用[两图自动探索](AZUR-EXPLORATION.md)。先核对原共享根、占用和暂停，再查看 `status` 中的 `full_exploration`。有未决提交时先读原回执。

新芽山谷的[独立刷怪模式](AZUR-FARM.md)需要单独授权。接续前读取当前刷怪轮次、STOP 和待发命中图。

家园种子采购、收菜、日周领奖、免费礼包、大世界巡查与稀有奇波停手使用[蓝原独立模块](AZUR.md)。先读取同一共享运行目录中的模块状态和蓝原专用 STOP。

先通过本机配置入口执行 `maa status --game azur`。在输出的共享运行目录中，读取 `state/azur-kibo/` 下最新的 `pause-*.md`、`survey.json`、各点回执和 `STOP`。已验收的地图/点位 ID 从巡查中跳过，未决施法先读原证据，已试且计数未增长的属性保留在原记录中。家园收取有单独回执。用户明确要求暂停时保留蓝原专用 STOP，后续按用户的恢复指令接续。[云蓝原运行说明](AZUR-KIBO.md)

跨游戏的统一入口、共享账本路径和迁移步骤见 [Daily Automation](DAILY-AUTOMATION.md)。 方舟和少前 2 先按[原生 MAA 路线](MAA-NATIVE-DAILY.md)执行和验收，旧 PC 分支不作默认回退。

默认路线请先读 [MuMu 三游戏固定清单](MUMU-DAILY.md) 和 [证据命令](MUMU-EVIDENCE.md)。下文说明已有阶段和审计；少前2与终末地的 Win32 命令是显式 PC 旧路径，MuMu 阻塞时不要运行。

## 通用准备

在仓库根目录运行命令。新机先按 README 初始化 config.local 并确认软件路径、固定版本、执行授权起始游戏日。不要把 ready/enabled 当作一次性跳过现场核验的开关。四款游戏按[可用内存](SCHEDULED-DAILY.md#按内存启动)分组。不要同时启动两个工作副本。

1. python scripts/daily_pipeline.py status 和 python scripts/daily_audit.py 只读现有记录。
2. 核对当前游戏日与独立阶段 attempt。存在失败、未知或进行中的 attempt 时读恢复说明，不重新执行。
3. 默认先跑 `python scripts/mumu_daily.py plan --game <游戏>`；该命令只读。明日方舟的另行授权启动仍用 prepare_game.py；少前2和终末地只有明确选择旧 PC 时才加 `--transport pc` 使用该启动器。
4. 查看真实进程、窗口、登录和最新画面。没有首页、界面白屏、UAC 未完成都停止。新鲜截图保存在 scripts/evidence/，不提交。
5. 同一游戏内各阶段串行执行、检查回调和实际结果、记录资源前后差异；全部要求完成后才清理。

默认目录：配置 config.local/，软件 tools/<game>/<version>/，运行脚本/状态根 scripts/。相对路径均从仓库根目录解释。Win32 HWND 必须现场重新获取并核对进程，不能复用历史数字。

## 明日方舟

固定 MAA v6.22.0、官方服、明确的本地 MuMu 实例和 loopback ADB serial。TL-9 已关闭；战斗无另获指定授权时跳过，不自动换关、不耗理智，继续独立核验非战斗。下面历史战斗执行行仅说明原适配器门禁，不能执行已关闭的 TL-9。

~~~powershell
python scripts/runner.py
python scripts/runner.py --execute --stage-reviewed --stage-evidence scripts/evidence/<已核验TL-9页面>.png
python scripts/ark_operations_v2.py
python scripts/ark_operations_v2.py --stage recruit --execute --page-probe <刚核验的四槽页探针JSON>
~~~

启动模拟器需要另外添加 --launch-emulator。runner 仅做基础任务、已授权的芯片组、允许的好友访问和奖励；公招、换班、信用购物使用 v2。逐槽核对是公招必做环节，禁止加急；无并行公招操作时，按方舟 Skill 核对当前空槽后即可执行。禁止把旧 operations、accelerated、补打战斗拼成另一次日常。

v2 固定顺序：Recruit → Infrast(mode=0 全设施集合) → Mall → Award。整批入口只预览；实机分阶段执行，基建在 [已核对的基建总览](MAA-NATIVE-DAILY.md#明日方舟的实际入口) 用 `--infrast-overview-probe` 交给 MAA，不再从主题首页启动。
公招先核四槽及待聘标签。普通招募至多补 4 槽，3/4/5 星九小时，只用免费联络，跳过高级资深槽，不加急。首页误入设置按[导航复核](MUMU-DAILY.md#主题首页误入界面配置时)处理。执行后以四槽倒计时和许可差额验收。

无人机只用于 Money 贸易站，不补货、不加工/训练/换助手。新原生基建执行都关闭自动交流与赠送；另行在不送不丢的路径凑齐 7 种才启动交流，缺线索单列，已在交流不重开。信用购物优先招聘许可，排除碳、家具、加急许可，不启用满信用强制购物。奖励任务不抽卡、不采矿、不领取源石相关奖励。

基础账本 state/arknights-<day>.json 与 operations attempt 分开保存。v2 记录全部 planned 阶段，先持久化 submitting/running，再启动受控 worker。成功必须同时满足 taskid、uuid、完整回调链、任务/配置/结果/事件哈希和 worker 收据。结尾 automation_completed_unverified 仍需实际奖励页验收。

基建收尾核对制造产物、订单、信赖、材料、换班和无人机。当天新增产出见[单项补收和贸易站加速](MAA-NATIVE-DAILY.md#基建收尾和当天新产出)，不重跑整轮。

## 少女前线 2：显式 PC 旧路径

三个适配器共享锁，但分别有基础、supplemental、breakthrough 防重放账本。它们固定 v2.8.4；安装为 v2.8.6，则只允许预览/审阅，不能通过改 VERSION 或重新下载覆盖安装来“适配”。

实际执行使用该 release 的 python/python.exe，以下命令中的 python 应替换为它：

~~~powershell
python scripts/gf2_safe.py
python scripts/gf2_supplemental.py
python scripts/gf2_breakthrough.py
~~~

仅在版本相符、已获执行授权且当前画面审核通过时，添加：
--transport pc --execute --hwnd <新鲜句柄> --screen-reviewed --screen-evidence scripts/evidence/<五分钟内当前页面>.png

- 基础：PrepareDailyTasks / PublicAreaDailyTasks / ClaimRewardTasks；官方 agent 必须成功注册 scroll_end 并加载 base+resource_pc。旧版领奖分支可能失败，失败后保留原回执。
- 补充：免费烹调及已有花浇水；没有花时返回，不播种、不拔除、不换种。**该补充脚本主动禁用喝茶支路**；喝茶仍由监督者检查当日免费次数并另行完成和记录，不能说脚本已经覆盖。
- 突破：监督者先确认最高已解锁、可扫荡的人形突破关卡，并打开扫荡准备页。现有 entry 不选择最高等级。只用自然/升级赠体力；加号/数量识别异常时停止，不用一次性固定坐标补救。
- 不用体力药、付费体力，不抽卡、不拆解、不打开不确定奖励箱。返回 3 表示自动任务结束、视觉验收仍待完成；不是全部日常成功。

每日烹调、喝茶、浇花和最高突破材料扫荡分别核验，记录活跃/每日目标、最终奖励页和实际体力变化。不要用活动值替代这些独立要求。

## 终末地：显式 PC 旧路径

固定 MaaEnd v3.1.0、MaaFramework v5.16.1、游戏客户端 1280×720 窗口。使用官方启动器；不直接执行游戏 EXE。Windows 安全桌面只由用户确认，之后检查 MaaEnd 实际进程及 /system/is-elevated 结果。

已有白屏问题未解决时不进行后续步骤。默认 preview 不访问 MaaEnd API；实际运行前需确认资源哈希与受审基线相符。

~~~powershell
python scripts/endfield_bootstrap.py --transport pc --instance dot-safe-<本日标识>
python scripts/endfield_bootstrap.py --transport pc --instance dot-safe-<本日标识> --hwnd <新鲜句柄> --execute
python scripts/endfield_safe.py --transport pc --phase daily --instance dot-safe-<本日标识>
python scripts/endfield_safe.py --transport pc --phase daily --instance dot-safe-<本日标识> --execute
python scripts/endfield_regional.py --transport pc --phase environment-monitoring --instance dot-safe-<本日标识> --execute
python scripts/endfield_stock.py --transport pc --phase sell --instance dot-safe-<本日标识> --execute
python scripts/endfield_stock.py --transport pc --phase buy --instance dot-safe-<本日标识> --execute
~~~

逐条执行并确认上一阶段已结束，不能把上述多条命令作为无监督批处理。
bootstrap 只为已经运行的程序建立隔离 runtime；connected/resource_loaded 不表示已登录。必须看 bootstrap 截图和当前主页后才执行 daily。

daily 包含好友访问、限定快速收菜、ProtocolSpace 目标库存和奖励。目标库存使用受审预设，见 policies/endfield-target-inventory-request.json 的 options.SupplyPlanLimits；该数值并非适合所有账号的建议，启用前应核对自己的库存与需求，修改策略时重新审阅完整性基线。单倍领取、无体力药/双倍许可；不为凑活跃升级武器/干员或合成。受审策略不继承用户 GUI 的任意其他任务。

云端按[六项日常](ENDFIELD-DAILY-SIX.md)逐项验收。默认不启用扩展购买和据点交易。两区 AutoSell 和 AutoStockpile 保持原阈值，逐区核对额度。五仓转交独立验收，发布后保留待收尾款。禁止非礼物稳定购买和上传 UID。

验证核心 100 活跃奖励可调用：

~~~powershell
python scripts/endfield_safe.py --transport pc --record-verification scripts/runs/<本次>/summary.json --evidence scripts/evidence/<实际奖励页>.png --activity 100
~~~

这个命令记录监督者的视觉确认，不读取截图语义；只有完整 daily 阶段安全结束且当天版本匹配的运行可写 success；rewards 单独阶段不能认证目标库存已完成。环境/出售/购买仍单独记录 verified 与证据。

## 人工验收字段与协调记录

原始任务回调、请求、结果及 SHA 绑定不可修改。监督者在实际观察后才向 summary 追加 verified、verified_at、verification_evidence（PNG path + sha256）和资源前后值；不删除失败字段来伪造通过。保留修改前副本在同一运行目录内。

覆盖审计读取明确的链接：
- state/daily-<day>.json 的 games.arknights.receipt 引用基础 summary，operations_receipt 引用 v2 summary。基础需要已完成 Fight 和 verified_at；v2 需要 verified=true、daily_reward_verified=true 及全部绑定证明。
- games.gf2.receipt 引用已验证的基础/每日总结，包含 day、verified、daily_reward_verified、daily_activity、daily_goal 与 PNG。supplemental attempt 还需 cooking_completed、tea_completed、watering_completed、partial_verified 和当日证据；games.gf2.breakthrough_receipt 或突破 attempt 必须绑定最高突破扫荡 summary，包含 verified=true、highest_sweepable_breakthrough_verified=true、natural_or_levelup_stamina_only=true 与实际 PNG，不能重复扫荡。
- games.endfield.receipt 引用 daily summary；regional_supplement.environment_monitoring / stock_sell / stock_buy 的 receipt 指向对应阶段 summary，包含正确 phase、automation_succeeded=true、verified=true 和 PNG。

方舟关闭战斗时，daily_pipeline prepared 仅需新鲜首页证据。芯片组走独立入口。prepared/run/collect/verified/closed 只管理各游戏的基础生命周期，补充阶段由监督者调用并补充明确链接；它不是自动串联所有步骤的全自动入口。不要为了推进状态而把未观察的值填成 true。

## 收尾

~~~powershell
# 先预览并核对精确进程
powershell -NoProfile -File scripts/finish-game.ps1 -Game arknights -Receipt scripts/runs/<v2运行>/summary.json -Python <本机Python路径>
# 确认后加 -Execute；旧 PC 少前 2 使用 -Game gf2 -Transport pc 与实际日常总结
~~~

仅终末地旧 PC 路径先经完整范围审计，再用 endfield_close.py --transport pc --receipt <summary> --execute 提交原生关闭任务，确认 Endfield 进程已退出后，用 finish-game.ps1 -Game endfield -Transport pc 关闭对应 MaaEnd。

清理回执写在 scripts/cleanup-<game>.json，供协调器链接。全过程保持 partial/unknown 与实际未完成项；关闭动作不等于日常完成。模拟器不由这个脚本自动关闭。

新增礼物、仓储转交/尾款、信用与回收按 [ENDFIELD-EXTRAS.md](ENDFIELD-EXTRAS.md) 执行。2026-11-19 游戏日起统一审计纳入其独立账本；原物资调度阈值不变。

## 新增监督账本

少前2新增四组按 [监督入口](GF2-SUPERVISED-DAILY.md) 分别处理：每日免费补给箱、班组补给/要务、调度领取/原队重派/逐周档、本期活动专用密钥物资模式。v2.8.6 的新入口没有自动点击后端，旧 v2.8.4 版本保护和禁购项不变。

谷地三仓按 [监督转交](ENDFIELD-VALLEY-TRANSFER.md) 处理，旧 endfield_extras.py --phase delivery --region valleyiv 的旧 PC 自动提交已拒绝；已有报价复用，下一步先预约，待接单与尾款到账分开。武陵、物资调度及信用范围不变。收尾额外检查两个新增审计，不伪造旧综合审计成功。

## 锁屏与分游戏就绪检查

Windows 锁屏不作为明日方舟的统一否决条件。仅官方服 MuMu 的受审本地实例通过 ADB guest 通道操作，不依赖宿主截图、鼠标或键盘；不解锁 Windows、不改安全设置、不切换 SYSTEM/session 0、不绕过 UAC。保持固定版本和现有账本/互斥锁/阶段证据门槛。

- 冷启动命令返回 0 仅表示请求已接受，不是 Android 或游戏就绪。已有实例必须复用，启动后有界等待真实 Android 状态。
- 核对实例实际 ADB host/port 与配置的 loopback serial 完全一致，再检查 get-state=device、官方包存在、通过二进制 exec-out screencap -p 得到新鲜可解码 guest PNG。不得改选其他在线设备。
- 监督者须实际看到已登录主页；标题页、加载页、黑白屏、卡死、缺失/过期画面或身份不明都不能开始消费型日常。静态主页可能正常，不能仅因两个 PNG 哈希相同就断言卡死；结合加载进展、响应及观察时间判断，无法判断则停止。
- 锁屏时芯片组审核与 v2 主页证据也必须来自 guest；PNG 格式、窗口/进程存在或 MAA 回调不代替视觉验收。
- 少前 2 与终末地的显式旧 Win32 路径仍须实时验证桌面和前台窗口；其默认 MuMu 路径用新鲜 guest 证据，不自动回退 PC。少前 2 的 MuMu ADB 锁屏需当前 [guest 证据](MUMU-ADB.md)，真实整链路锁屏日常尚未验收；终末地 MuMu 登录后的任务尚未验收。

`scripts/session_readiness.py` 是无 I/O 的监督决策函数，调用方传入独立实时观察；不是系统探针，不会启动、点击、截图或自动验收，也没有替代现有执行入口的门禁。它按游戏返回缺少的条件，仅所有条件通过后才能继续原阶段审核。离线测试不证明锁屏下整套日常已实测成功。


## Configured Endfield / GF2 workflows

See [fixed step commands, JSON settings and recovery](WORKFLOWS.md).
