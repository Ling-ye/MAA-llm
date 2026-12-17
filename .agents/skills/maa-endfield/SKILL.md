---
name: maa-endfield
description: 监督和审计明日方舟终末地 CloudWeb 源码日常与历史账本。区分核心、环境监测、物资调度、礼物、转交尾款、信用购物和回收的真实证据。
---

# 终末地日常

每次用户要求运行游戏，最终结论都用[五列清单](../../../docs/RUNBOOK.md#游戏任务的最终汇报)。按「说明执行项、执行具体内容、完成项、未完成项、未完成原因」逐项汇报，定时、临时、单项、补跑、失败和中断都适用。

以本文件向上三级为仓库根目录，保留完整仓库。先读 [运行说明](../../../docs/RUNBOOK.md)、[恢复说明](../../../docs/RECOVERY.md) 和 [验证边界](../../../docs/VALIDATION.md)。

## 默认云终末地

先读[云端排队和登录](../../../docs/SOURCE-CLOUD.md#云端排队和登录)。排队仍在时保持同一任务等待，读 launch-status.json 核对进度。进服、认证失效、过久未操作各自处理。看到同一账号的大世界且菜单可响应才开始日常。

锁屏或原 Windows 会话已断开不能直接判定无法运行。按源码运行说明先核对同用户原桌面、窗口和新画面，再分别验收官方会话、游戏内任务和领奖。无帧或黑屏停止点击。

使用[源码 CloudWeb 运行说明](../../../docs/SOURCE-CLOUD.md)和 workflow.py 逐阶段执行，使用现有共享账本和云游戏实时截图。检查 controller 支持范围以及每次真实结果。

五级「金币之祝」默认按当前自然理智计算可刷次数；同日补刷保留独立回执，不用旧成功记录封锁新恢复的理智。未核实的战斗仍禁止重复提交。检查两区调度券用仅导航的 `tickets-valley` / `tickets-wuling` 页面，不触发买卖。

## 历史 MuMu 官服 Android

先读 [MuMu 路由与固定清单](../../../docs/MUMU-DAILY.md) 和 [证据命令](../../../docs/MUMU-EVIDENCE.md)。用专用实例与精确 loopback serial，核对官方游戏包、渠道、相同账号和新鲜 guest 主页。安装、标题与官方协议界面均不证明已登入或日常适配。现未验收完整 Android 游戏日常、真锁屏或无人值守；版本不合、未登录或证据欠缺就停，不回退 PC 或搬用 Win32 入口。

先 `python scripts/mumu_daily.py plan --game endfield` 及 `status`；工具只管理证据和账本不操作游戏。核心/单倍领奖、两处监测、两区卖/弹性买、谷地 -80% 礼物、装箱快速转交、先查两区旧尾款、信用领取/购物/按规则刷新、两区远程回收均分开验收。已有报价先看状态，待接单、定金和尾款不混算，不盲装重试。

## PC 旧路径：仅明确选择

### 启动与前提

1. 只读检查 scripts/daily_pipeline.py status、scripts/daily_audit.py 与 core/regional/stock 独立 attempt；北京时间 04:00 切日。同日不能换空工作副本重放。
2. 按 [README](../../../README.md) 预览固定 MaaEnd v3.1.0 release 下载/初始化；MaaFramework 必须为 v5.16.1，关键资源哈希变化即停，不能盲更新安全基线。
3. python scripts/prepare_game.py --game endfield --transport pc 默认预览，授权后加 --execute。通过官方启动器启动游戏，不直接运行 Endfield.exe。
4. UAC 请求不等于启动成功。用户处理安全桌面后，核对真实 MaaEnd/游戏进程、可执行路径、权限和画面。不得代点 UAC、改系统安全/显示/网络设置或干扰其他程序。
5. 本仓库不保证启动器在所有环境正常工作。遇到白屏时记录阻塞并核对进程；没有登录主页证据不得继续，不擅自更改系统设置排障。
6. 实际客户端须为 1280×720 窗口；使用新鲜 HWND 和唯一 dot-safe- 前缀 runtime 调用 scripts/endfield_bootstrap.py。bootstrap 只连接已运行程序；connected/resource_loaded 仍须人工核验登录主页。

### 分阶段执行

- scripts/endfield_safe.py --phase daily：先预览，再显式 --transport pc --execute；目标库存保留受审数值，单倍领取，无体力药/双倍许可，不升级或合成来凑活跃。
- scripts/endfield_regional.py --phase environment-monitoring：独立 attempt，查看实际路线结果，部分路线完成不能算全成功。
- scripts/endfield_stock.py --phase sell 和 --phase buy：分别预览/执行/验收，使用 AutoSell / AutoStockpile 的两地区弹性物资策略。
- 物资调度仍只用 AutoSell/AutoStockpile，阈值不变。仓储阶段经当前操作者授权后独立处理：谷地三仓用 endfield_valley_transfer.py 监督账本，武陵沿用 endfield_extras.py；禁止把它充作物资调度。仅谷地精确 -80% 礼物允许独立购物，其他稳定购买、据点交易、UID/数据上传及基质销毁保持禁止。
- 动态购买没有独立验证的硬支出上限；检查实际数量和调度券。额度耗尽时记录 no-op，不反复执行购买。
- 核心奖励、环境监测、卖、买各自有真实证据；100 活跃和 coordinator closed 不能替代它们。

禁止源石/付费货币、体力药、双倍许可、抽卡、拆解、废弃基质及未授权资源操作。

### 新增每日范围

先读 [新增任务操作与边界](../../../docs/ENDFIELD-EXTRAS.md)，运行 scripts/endfield_extras.py --status。每日先检查两区已完成转交尾款，再逐商品购买谷地 7 种精确 -80% 礼物、逐节点装箱转交、两区远程回收；信用先领取，再优先嵌晶玉/武库配额，单次刷新后重新审阅货架。
只用新增入口；旧 regional delivery 入口不用于该流程。每次 --transport pc --execute 需五分钟内画面和审核 JSON，默认预览。空账本不能覆盖旧目录同日历史。
信用黑名单/稳健刷新/刷新耗尽任意购买分支均禁用；每天最多 2000 信用、4 次刷新共 560，每次只处理一个目标或一次刷新。信用购买/刷新和新封装尚未实机验收，保持监督，不说已全自动验证。
每商品/节点/地区/货架有独立防重账。回调成功后仍需 --verify；无可处理项用 --observe 留真实证据。原生填满与礼物数量上限依赖逐项画面审核，不宣称独立 OCR 硬计数。
转交仅代表委托已发出，待接单/待送达不是尾款已到账；以后每日先领取已完成尾款。该入口不支持自动导航送货，禁止自动导航/接单回退和盲重试。
统一审计从 2026-11-19 游戏日起要求新增 18 个范围及全部信用中间步骤。已有同日旧回执必须阻断重跑，保留原始失败和人工恢复记录。

### 中断与收尾

提交超时或回执不明时停止本 runtime、保留 attempt，不重复 tasks/start。原有严格限定的 pretrade parse recovery 只在全部原始证据证明尚未交易时可用，不能泛化为重试开关。详情读恢复说明。

全部所需阶段完成并有奖励证据后，使用 scripts/endfield_close.py 的原生 CloseGamePC，核验游戏进程消失，再用 scripts/finish-game.ps1 -Game endfield -Transport pc 关闭对应 MaaEnd。不得结束无关进程。

维护时仅运行离线测试。本仓库尚未验证从全关闭状态启动、三游戏全完成并退出的无人值守链路。

低库存/未知订单必须停下，保留仓库、订单标识及失败截图；地区尾款检查不等于全部订单到账，按 orders 记录待接单/待送达及到期提示。资源受限是 recorded_limited，不计全完成。

### 谷地三仓既有监督入口

[谷地三仓监督转交](../../../docs/ENDFIELD-VALLEY-TRANSFER.md) 替代旧谷地 delivery 自动提交，使用 scripts/endfield_valley_transfer.py。只提供计划、预约、记录与审计，没有游戏输入后端；--execute 拒绝。武陵与其他阶段不变。

下一步会生成报价，必须先预约；已有报价只复用，不重新装箱。材料悬停名称、数量、实际库存和仓容须绑定当前节点/订单。只白色快速转交，禁黄色开始运送及导航；已发布待接单与定金、尾款到账分开。低库存/部分装入/未知提交保存原状态，不重试，不伪造原生材料绑定或旧综合审计成功。

### PC 旧路线诊断边界

旧 PC 客户端只在用户明确选择时使用。厂商启动器进程存在、已签名或请求返回成功，不等于客户端窗口真正出现。安全提示被取消/未确认就停，不绕过或直接运行游戏 EXE；窗口白屏、更新或实机版本未知仍不算已登录。核对官方启动器、MaaEnd / MaaFramework 固定版本、当前客户端真实窗口和最新主页后才可进入旧任务。此诊断不改变 Android 验收、日常定时暂停或默认 MuMu 路线。

[前台依赖审计](../../../docs/MUMU-ADB.md)不修改已选的原生 PC、暂停或核验边界。MuMu ADB 不能操控 PC 终末地、鹰角启动器或 UAC。

### 新版 MaaEnd（PC，独立验收）

先读 [新版兼容流程](../../../docs/ENDFIELD-MAAEND-RELEASES.md)。v3.3.0 / MaaFramework v6.0.0-beta.3 可用按进程归属发现本机 API 的只读探针；独立维护脚本覆盖快收、已有奖励和按目标库存消耗自然理智，不能替代上面的完整日常，也不绕过同日防重。新版本仍须逐阶段审阅和验收。

执行与收尾按 [PC 日常验收清单](../../../docs/ENDFIELD-PC-CHECKLIST.md)。全量关闭入口仍要求真实全量凭证；所有可执行项已做完但仍有未适配/受限项时，用官方菜单正常退出并验证客户端退出，分别记录退出成功与日常部分完成。战斗、结算、未知提交或用户接管期间不退出。保留空闲 MaaEnd 与启动器。

新版 PC 启动先用 `scripts/endfield_mxu_launch.py plan --transport pc`；确认窗口和正常桌面后按启动器、MaaEnd、原生 LaunchGamePC 顺序执行。提交超时用 `recover` 只读复查，不重发。新版两区回收使用 `scripts/endfield_extras.py --transport pc --mxu --phase recycle --region valleyiv|wuling`，分区独立记录实际奖励和现场无剩余；详见新版兼容流程。

PC 端先用 [终末地生命周期脚本](../../../docs/ENDFIELD-PC-LIFECYCLE.md) 的 `status`、`start`、`exit`，不要直接调用游戏 EXE 或强行结束进程。用户明确要求退出当前游戏可调用 `exit --execute`；全量日常收尾仍保留完整验收条件。默认只复用已启动并核对路径和哈希的 Games.exe 或已运行的游戏，不走旧 Launcher.exe，不自动重弹 UAC。关闭游戏本体后保留启动器与 MaaEnd。UAC 结果、游戏窗口与登录要分别核实；退出未核实就如实报告。

## 云端信用与自然理智

- 信用先领。每架只买嵌晶玉、武库配额，以及至少减 75% 的协议棱柱和折金票。协议圆盘及圆盘组不在清单。每次只提交一个已审核商品；用 card_roi 和 item_name_roi 绑定实际单卡，棱柱和折金票还需卡内 discount_roi，购买弹窗独立核对商品、价格和余额，提交后核对实际扣款。旧「购买任意物品」与稳健刷新回退均禁用。无符合且可买的目标时，按 80/120/160/200 的现行价格与余额/预算逐次刷新，每次都重新审核四种商品。
- 默认 currency-highest 调原生 ProtocolSpace，T-Creds（锡币之祝）五级、单倍、自然理智、成功场数不限，不走库存检查、不吃药、不耗双倍许可。实机核对关卡和单次消耗，刷到理智低于单次花费才验收；最高档未解锁、战斗失败或未到理智不足，不算完成，不自动降档。保留旧账本，不重放未知提交。

优先固定入口 endfield_cloud.py credit-auto --execute --home-evidence <当前云帧>；credit-plan 是原生 OCR 只读预演。自动脚本负责货架识别、白名单、折扣、选品、刷新条件和每笔扣款核对；LLM 只处理 OCR 不一致、原始货位无法唯一对应、断线、扣款待定和最终汇报。


### 四号谷地超额调度券

每次日常先核对两区余额。这项只适用于四号谷地：仅用明确超过当前游戏上限的券买「雅各布的遗产」，不要求折扣，不动正常额度，不改买其他商品。用源码云端运行说明中的「四号谷地：超额调度券兑换」入口，以实机数量、总额、到账与剩余券分别验收。

## 两区地区日常独立验收

使用 `endfield_cloud.py regional-plan`、`regional-tickets` 和 `regional-audit`；详见 [CloudWeb 地区日常](../../../docs/SOURCE-CLOUD.md#两区地区日常的固定入口)。分别核对四号谷地、武陵的调度券余额和上限、两区尾款和五仓、两区远程回收、弹性卖出与买入、七种谷地礼物，以及城郊和首墩两处监测。核对单项原回执和提交状态，按源码运行说明处理已明确的监测导航失败。不能因日活 100 或客户端已退出而省略。仓储以订单监督账本预约、由固定 MaaEnd 节点提交已核对的装箱或白色快速转交，再逐单验收；不调用带接取/运送回退的整条送货脚本。
