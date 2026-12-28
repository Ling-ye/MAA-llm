# 源码版 MAA 与云终末地

日常卡住时先运行 `python scripts/endfield_cloud.py acceptance`，见[逐项验收与导航恢复](ENDFIELD-ACCEPTANCE.md)。已结束的好友、监测与重建禁区任务可先预览 `verify-saved`。

三款助手各用一个固定提交。游戏任务、识别模板、资源与项目自己的代理取自源码。Windows 编译器、WebView2、MXU、MaaFramework SDK、OCR 模型和 Python 包属于构建或运行依赖。源码、构建目录与日常账本分别存放。

| 游戏 | 源码版本 | 调用方式 |
| --- | --- | --- |
| 明日方舟 | MaaAssistantArknights v6.22.0 | 源码编译的 MaaCore、同提交 Python/asst 和 resource。原有 runner 与公招/基建入口直接使用这份安装 |
| 少前 2 | MaaGF2Exilium v2.8.6 | 上游 install.py 装配源码 agent、任务和资源。源码安装中的 MaaGF2Exilium.exe 可选择中文模拟器资源，MuMu 的 daily-rewards 阶段通过源码运行时识别并点击日活领取按钮，复用现有预约与 guest 画面证据。旧版 PC 适配器仍要求 v2.8.4 |
| 终末地 | MaaEnd v3.4.0-beta.5 | 源码 CloudShell 载入国服云网页。MaaFramework Python 直接连接 CloudWeb 控制器，依次加载国服、云游戏、云网页三层资源，有自定义节点的任务绑定源码 Go 和 C++ 代理 |

## 帝江号维护卡在菜单时

先退出其它菜单，确认大世界能响应，再执行各舱维护。若仍卡住，只读核对原进程、请求、前后截图及框架日志。新任务最多连续尝试六次通用返回。原任务必须已失败，且完整记录只能包含进入总控前的导航和返回键。发生任何舱室动作、日志缺失或状态未知均不适用。

核实原始结束画面后，执行 `endfield_cloud.py reconcile-navigation --step dijiang-cabins --home-evidence <原任务的 after.png> --execute` 追加复核。保留失败回执，恢复响应后只从新鲜画面接续一次。快收、生产状态、会客室、培养与心情逐项复核，不能把空闲当作已开工。

## 仓储材料身份复核

先确认帝江号连接的地区仓库与目标地区一致。可用 inspect 的 stock-valley 和 stock-wuling 查看产物分类。货物类型页的“下一步”只打开清单，满箱页的“下一步”则会扣库存并生成报价。材料库存影响列表排序，每仓重新检查名称和位置。蓝铁装备原件支持第三行第二列或第三列，赤铜耐压罐支持第一行第二列。数量调节只用选中材料自己的滑块，避免自动填充混入其他材料。持续生产中的库存按报价与复读凭证核验，不用推算数代替实际余额。

跨区查看时，如果仓储页与材料详情的库存不一致，先停止装填。获准前往四号谷地时可通过 `inspect --page valley-hub` 单独导航到枢纽基地区，再核实当前区域、仓库和新材料图。不能把跨区库存差异自动解释为足量。

进入指定仓库，选择货物类型后先核对空箱和货物清单。普通鼠标移动可能只触发云客户端的浮球。用 `endfield_cloud.py inspect-cargo --step transfer-<节点> --cell <列> <行> --home-evidence <当前帧> --execute` 在原 CloudWeb 窗口长按单个图标，保存按住时的详情和松开后的页面。列、行从 1 开始，只接受首屏完整的 5 列 4 行。核实同一物料名称、单件体积、库存和货箱容量，确认松开后仍为空箱。详情不清、装箱进度变化或释放异常时停止该仓，不能推断名称。

在装有 RapidOCR ONNX Runtime 和 Pillow 的本机视觉环境中执行 `python scripts/endfield_cloud.py cargo-check --review <inspection.json>`。它仅离线识别，拒绝 `--execute`。三种倍率分别读取名称、货物卡库存、详情库存和单件体积。支持本次核过的两种位置与物料组合，其他布局需要独立审阅。冲突、低库存、无法整除、超过数量限制或低置信度时不得预约。返回数量表示满箱所需数量，不能当作可用库存。

对于 inspect-cargo 采集的材料图，只有返回 consistent 且 hashes_bound_at_capture 为 true 时，才可将完整输出放入装箱审核的 cargo_check 字段。预约和报价提交前分别核对该字段、节点、库存、数量及原图哈希。旧版未绑定截图的复核结果只作排查。仍需查看当前库存、空箱、控制和报价状态，且操作者已授权。

此检查没有装填、报价、发单或接单动作。后续仍按逐仓账本处理。会客室的独立超时需要复核原始失败和动作轨迹，不能释放任何仓储未决提交。

## 只续办已接取的两张监测卡

仅在同日原始任务明确失败、两处终端都显示另外两张已收录、对应任务均为「前往任务」时检查此入口。原任务的时间段、进程、父任务、版本、首尾画面、两条动作链均需匹配。保留完整的框架事件，包括任务边界、开始、成功、失败及失败原因。

对「储备站周围的生态环境」和「环形瀑布」，先检查原任务起止、请求和画面摘要。使用同一任务的完整框架事件。只接受两张任务均已接取、储备站西侧地图传送超时、环形瀑布快捷传送选择超时且无拍照或领取动作的组合。复核当天两个终端仍为相同待办，原生恢复只允许点击对应「前往任务」。每组仅一次，复查六张卡，不复用其它组合的证明。

在原 .attempt.json 同目录独立保存 .attempt.tracked 文件。使用与原监测证明一致的 original_sha256、scope 和 trace 数组。先调用 `tracked_review` 离线核对。仅当码头水车与净水温控装置都在快捷传送选择后超时、未触发拍摄，才可使用 `endfield_cloud.py run --step environment-monitoring --resume-tracked --execute --home-evidence <当前终端图>`。该次仅允许两张已接取任务的「前往」，不重新接取。一次恢复后复核两个终端的六张卡，任何未决保留原图和回执。

本船会客室在打开线索库时识别超时，核实已停止后，可将此阶段原始事件数组存为 .attempt.trace，将该回执的 SHA-256 单独存为 .attempt.review。核对原阶段确实在打开线索库时终止。仅允许互不重叠的好友、监测、地区任务、日常领奖或空闲退出继续。不能再提交该舱室任务。

## 满仓报价复核

武陵试验园区的灼铜装备原件在满库存时可能看不出净扣量。只允许在原预约、唯一原生装箱请求、固定版本、完整数量检查、前后图片摘要、同一货物和重新打开的同一报价都匹配时记录报价。已预约转交的不得重走装箱。净变化与选中数量分开记录，实际扣减保留未确认。转交仍须逐仓授权，只用白色快速转交，尾款另验。

## 报价失败复核

官方云端的报价列表可能因压缩而丢失黄色标记。首行票券模板、连通区域、原价格分档、数量与余额约束仍同时生效。游戏容量与个人策略停卖线分别核验。

1. 检查原任务已终止、版本、请求与前后画面哈希。人工核对完整框架日志及同一任务的 sell-nodes.jsonl。只接受谷地第一件未达标、第二件达标后停在好友价页面且从未进入出售或武陵操作的完整顺序。出现成交、未知或证据缺失不得继续。
2. 复核人将原 .attempt.json 的最后一个后缀替换为 .review 作为**新文件名**，保留原文件。写入 JSON，attempt 为原文件 SHA-256，trace 为该次 sell-nodes.jsonl 的 SHA-256，terminal 为 failed_before_trade。该复核只确认没有成交，不能代替成功回执。
3. 再次确认两区余额、当前页面和授权。只允许一次 `endfield_cloud.py run --step elastic-sell --resume-price --home-evidence <当前帧> --execute`。原失败与独立的 .recovery.attempt.json 同时保留，核验时绑定原复核摘要。按两区实际数量、单价、库存及券差额验证。已提交或有恢复记录时不再发起。
4. 码头水车、净水温控装置也使用限一次的备用传送文字识别。旧六路线恢复凭据不能套用在这些轮换卡片上。缺卡、导航超时、拍照、领取分别核对。终止且哈希吻合的监测失败可与地区日常、好友、舱室和空闲关窗分别检查，不代表监测已完成。

## 取得和构建

在本仓库运行以下命令。源码默认放在被 Git 忽略的 `tools/sources`。多个 worktree 可以用 `MAA_SOURCE_ROOT` 指向同一份已有源码，也可在本地 runtime.json 设置 `source_root`。Git 未加入 PATH 时，可以用 `MAA_GIT` 指定可执行文件。fetch 会核对实际 Git 根目录和提交，已有不同提交的源码树会报告差异。

```powershell
foreach ($game in 'arknights','gf2','endfield') {
    python scripts/maa_source.py fetch --game $game
}
```

Windows x64 构建使用 VS 2022 C++ Build Tools、Windows SDK、CMake 3.28+ 和 Ninja。终末地还需要 Go 1.25.6 或兼容版本。在开发者终端准备这些上游依赖。

- 少前 2 按固定标签的构建布局放置 MaaFramework 的 `deps/bin` 与 `deps/share/MaaAgentBinary`、带匹配绑定的 `deps/python` 和通用前端 `MXU/mxu.exe`。上游安装器会重建源码树自己的 install 目录，账号配置应放在独立运行目录。
- 终末地把官方 Windows x64 MaaFramework v6.0.0-beta.3 SDK 解压到 MaaEnd 的 `deps`，使 `deps/include`、`deps/bin` 和 `deps/share` 可见。build 将创建 `.venv-runtime` 并编译 Go、C++ 和 CloudShell。

```powershell
python scripts/maa_source.py build --game arknights
python scripts/maa_source.py build --game gf2
python scripts/maa_source.py build --game endfield
foreach ($game in 'arknights','gf2','endfield') {
    python scripts/maa_source.py check --game $game
}
```

`check` 检查固定提交和必需产物。`list` 读取实际源码，方舟列出 Asst 方法，少前 2 和终末地列出项目接口中的任务、入口、选项与当前控制器支持情况。

## 少前 2 直接调用源码领奖

`python scripts/gf2_source.py plan` 从固定提交读取中文模拟器资源和 `claimDailyActiveCommissionReward` 的定义。真实运行时由源码安装的 Python 加载同目录 MaaFramework，连接配置的专用 MuMu。先在每日订单页核对日活奖励并完成原有 daily-rewards 预约，使用新的 guest probe 调用下列命令。

```powershell
python scripts/workflow.py step --game gf2 --step daily-rewards --mode execute --probe-proof <已审核的guest凭证>
```

这一调用按当前画面识别「每日订单」和「领取全部」，提交一次后检查原 guest 身份并保存结果截图。随后按原来的 daily-rewards 验收检查日活和四档奖励。已有显式 `--xy` 的单步调用仍通过受监督 ADB 点击。上述源码领奖的配置和防重分支已有离线回归，实际账号结果需单独核验。

## 云端排队和登录

通过现有 prepare_game.py --game endfield --execute 或 endfield_cloud.py launch --enter-game --execute 进入。同一个窗口只保留一条启动任务，不点击退出排队，不购买时长。每次启动的 runs/endfield-cloud-view-*/launch-status.json 记录当前阶段、总耗时、阶段耗时和最近一次排队识别距今秒数。

| 阶段 | 出现条件及处理 |
| --- | --- |
| portal | 先核实有效畅玩卡或免费时长。180 秒没有进入下一阶段时留窗核查。 |
| queued | 排队文字及退出排队控件同时出现。只等待，只要持续识别就保持原队位。连续 180 秒失去排队证据且没有明确转场，保留窗口核查。 |
| connecting | 进服连接阶段单独等待 180 秒。 |
| login / loading | 进入标题页、加载页后各给 300 秒。重复识别同一阶段不会重置时钟。 |
| manual | 认证过期、登录、协议、维护或会话已结束时停下，核实原窗口与提示。不得代办认证或点击协议。 |
| world | 确认大世界后核对实机和只读菜单响应。不得用进服成功证明日常完成。 |

原窗口或进程变化、STOP、无效画面时保留现场，先读进程和原回执。排队等待不适用于战斗、购买、装箱或领取。跨游戏日重新核对当日授权和账本。

## 云端运行

在本次 worktree 的配置目录初始化或复核本机配置。运行命令前将 `MAA_RUNTIME_ROOT` 指向已有账本，将 `MAA_CONFIG_DIR` 指向本次使用的配置目录。按本次授权设置 runtime.json 的终末地执行开关和允许游戏日。旧 daily-workflows.json 如果仍指定 PC，按本分支示例更新终末地段并保留已审核的少前 2 设置。调度器使用哪个工作树，应与人工运行保持一致。

```powershell
python scripts/maa_source.py list --game endfield
python scripts/endfield_cloud.py plan
python scripts/workflow.py plan --game endfield
python scripts/daily.py status --game endfield
```

`endfield_cloud.py plan` 按实际源码标明上游允许的控制器与本仓库已接线的阶段。`workflow.py step` 默认只列出命令。获单阶段授权后可调用源码运行环境。

```powershell
$source = python scripts/maa_source.py check --game endfield | ConvertFrom-Json
$python = Join-Path $source.checkout '.venv-runtime/Scripts/python.exe'
python scripts/workflow.py step --game endfield --step launch --mode execute
& $python scripts/endfield_cloud.py capture --execute
```

已登录远程桌面使用 CloudWeb 时，可在本地 runtime.json 中设 `"cloud_desktop": "verified-rdp"`。脚本用 Windows WTS 查询实际活动桌面及协议，要求调用者处于唯一活动且解锁的 RDP 桌面，核对桌面 shell 的进程、会话和用户，再检查各会话游戏进程。通过后 CloudShell 直接启动在调用者所在桌面。此项只适用于云终末地，默认仍以物理活动控制台进行交接。

配置一次即可用单条命令进入游戏。已审核的本机 profile 可设置 `execution.endfield.cloud_launch.enabled` 并将其 `runtime_root` 指向既有共享账本。这项许可只覆盖启动。进入游戏的命令会核对账号页面显示的有效畅玩卡或正数免费时长，处理官网启动、排队和标题页，返回实际游戏画面路径。

```powershell
python scripts/prepare_game.py --game endfield --execute
```

远程连接断开不等于 Windows 桌面或 CloudWeb 无法工作。在显式配置 `verified-rdp` 的本地档案中，没有其他活动桌面、同用户的原会话 Shell 可见且身份未变时，可尝试启动专用 CloudShell。进入游戏前必须取到该构建、该进程、该窗口的新帧；黑屏或无帧时不点击。有画面也不代表已登录、已进入游戏或已领奖。

已显式设置共享运行目录和 profile 的调用者也可使用 `python scripts/workflow.py step --game endfield --step launch --mode execute --enter-game`。仅准备外壳时省略 `--enter-game`。遇到云服务正在保存上次会话，脚本识别该提示后等待并有限重试。

首次进入官方页面时核对账号与可用时长，进入游戏后核对任务页。以单次领奖为例，先在行动手册「日常」确认当前黄色任务行确实可领，再把该次 capture 返回的文件传给入口。

```powershell
python scripts/workflow.py step --game endfield --step recover-activity-rewards --mode execute --home-evidence <已核对的云任务页PNG>
& $python scripts/endfield_cloud.py capture --execute
python scripts/workflow.py step --game endfield --step recover-activity-rewards --mode verify --home-evidence <结果PNG> --observation "<实际条目与活跃度变化>"
```

如果单条日活领取因入口页面错误而识别超时，仅在原始固定版本、原请求及首尾帧哈希一致，且同一进程的完整任务链证明唯一动作是 `DoNothing`（零框、零输入，随后 `recognition_timeout`）时，才允许 `endfield_cloud.py reconcile-navigation --step recover-activity-rewards --home-evidence <原任务after.png> --execute`。该命令只追加原件绑定的证明，不改原失败回执、不重发单条领取。随后从新核实的日常任务页调用独立 `claim-daily-rewards`，逐项验收活跃档位；信用、邮件、仓储等独立阶段保持原有授权及预约边界。任何缺帧、未知提交、点击、子任务、进程/任务身份不符均保留拦截。

`recover-activity-rewards` 识别并领取一条已完成任务。`claim-daily-rewards` 使用日常列表的原生领取流程。`inventory` 将现有目标库存、自然理智、单倍领取配置翻译为该提交的选项。好友、帝江号快收与舱室、两处环境监测及两区弹性物资买入分别调用各自的源码入口。

礼物、信用、尾款和两地回收沿用 endfield_extras 的分商品、地区、货架轮次等边界。执行时附 `--review <事前审核JSON>`，验收时附 `--review <结果审核JSON>`。结果携带 outcome、凭证哈希和对应资源差值。缺货、没有可领项等现场结果用 `--mode observe --review <观察JSON>`。五个仓库在 CloudWeb 中共用逐订单监督账本。`transfer-<节点>` 通过 `--mode reserve`、`record-quote`、`reserve-transfer`、`verify` 记录人工装箱和白色快速转交，预约核对同区尾款与当前云画面。审核 JSON 使用 controller=CloudWeb、当前源码版本及框架版本，字段见[转交账本](ENDFIELD-VALLEY-TRANSFER.md)。固定标签的 AutoSell 清单没有启用 CloudWeb。本分支的 `elastic-sell` 通过本地适配调用原生双区扫描、分类比价、滑条和成交节点。每件保留策略中的目标数量与三档价格，提交前读取总价并复核调度券余量。实机已验证两区扫描、停卖判断、七种库存比价、前往达标好友，以及监督核量后由源码节点提交并结算。全自动卖出时，上限数字若在切页中读为零，必须重新识别正值才能继续；这项最终修改经离线回归，尚待下一轮符合条件时实机检验。物资调度和仓储转交分别核验。

卖出验收用 `--mode verify --review <结果JSON>`。结果需含 `game_day`、`phase=elastic-sell`、`controller=CloudWeb`，以及按 `valleyiv`、`wuling` 区分的 `screens`（path、sha256）和 `facts`（outcome、balance_before、balance_after、quantity）。成交地区还需提供 sales 清单。每项记录 item、price_band（moderate/large/massive）、quantity 和 unit_price，实际数量与调度券余额增量必须分别对上合计。未成交时核对两区原因与余额。环境监测、好友、舱室和弹性买入沿用对应阶段的 screens/facts 结构。

最终日常奖励验收的 `--review` 包含 `activity`、`claimed_tiers` 与结果图的 `evidence_sha256`。运行 `python scripts/workflow.py step --game endfield --step daily-audit --mode verify`，退出码 0 表示规定阶段均有可复核回执，且日活 100、五档均已领取。缺项、资源受限和未决回执返回 2，通过 checks 可定位。同日旧 PC 回执经任务 ID、哈希和画面核验后显示为 `verified_on_previous_route`，原阶段继续防重。与当前阶段无重叠的终态回执允许交接。窗口退出与游戏日完成分别报告。

若完整任务误把动画帧识别为空，先检查原 run 的 sell-nodes.jsonl、截图和源请求。`endfield_cloud.py run --step elastic-sell --recover-valley-scan --execute --home-evidence <PNG>` 只识别已证实成交前中止的谷地场景并保留独立续跑回执。若所有物资已比价、仅一项达标但滑条读取上限失败，在对应出售页人工核准数量及总价后可使用 `--finish-reviewed-sell --review <表单JSON>` 替代 `--recover-valley-scan`。表单需提供 region、item、price_band、unit_price、stock、balance、cap、quantity；源码复核分档、实时界面与原账本后只提交一次。终态不明或已有成交时按原记录恢复。

### 帝江号云端传送确认失败

`safe-maintenance` 优先使用 MaaEnd 原确认节点。若在帝江号页面，新增后备节点须同时识别地图、帝江号标题、协议传送点和右下角「传送」才允许点击；不降低通用按钮阈值，不影响其他场景。实机已确认一次替代节点成功传送，产物、会客室线索分别到账。

仅当原始 `safe-maintenance` 报告是固定版本、同日的 `recognition_timeout`，且完整框架动作链证明只点了地图和选点，尚未传送或点击任何领取时，执行 `endfield_cloud.py reconcile-navigation --step safe-maintenance --execute`。工具核对原始请求和首尾帧、保留原回执、另写证明，随后只允许一次新鲜画面的补跑；与此无关的阶段不再被原导航失败拦下。部分领取、动作未终结、丢失证据或第二次提交失败必须保留拦截，不能删账。 若库存规划在进入背包后因 `SyncItemDataRunFull` 失败，且完整证据只有菜单和同步动作，`--step inventory` 可解除对独立阶段的拦截；库存仍记失败，同一入口不自动重跑，也不绕开库存策略消耗理智。 环境监测若确认为「水竹铃」传送识别后终止，首墩仍有未收录项且主任务已结束，可传原始失败后截图用 `--step environment-monitoring --home-evidence <after.png>` 记录部分结果。只放行独立阶段，不重跑整项、不通过每日完成门禁。

历史有界补刷（不再是默认策略）：仅在上述库存预战失败已证实、原培养素材页审核通用货币低于配置目标时，使用 `endfield_cloud.py run --step inventory-currency-fallback --execute --home-evidence <当前云画面> --review <库存审核JSON>`。审核记录真实 `currency_stock`、`stock_evidence_sha256`（原库存失败后帧哈希），并显式确认 `stock_verified`、`fixed_level_one_single_natural_only`。MaaEnd 只选通用货币 I，最多三次成功或首次失败即停，单倍自然理智、不使用药或双倍券。保留独立记录，不把补刷等同于按库存全套完成。若先领过部分日活，则补刷验收后只允许一次独立 `claim-daily-rewards-post-fight`，再核对活跃和档位。 云端「进入协议空间」的按钮检测失败若有完整未入场动作链，可凭原失败画面解析并从同一锡币之祝一级页一次性恢复；确认同时识别关卡标题、40 理智和完整按钮文字，成功进场后不再重放。

信用补办仍使用 `credit-auto`。会客室仅在原件、审核摘要与完整轨迹证明打开线索库超时后放行信用操作。监测须由关联补办回执验收通过。舱室原失败仍保留，其他未决操作继续拦截。

上次因余额不足停止刷新时，重新核对同日原货架、四类商品、刷新次数、报价和剩余预算。仅余额增加且可以刷新时继续。货架改变、已有待确认扣款或出现可优先购买的商品时停下复核。新刷新绑定原审核摘要，验收后另存下一架审核，原记录保留。其他停止原因不重新开启。实机刷新次数和原审核不一致时停止，保留独立证据，不补造刷新回执。

信用商店可用 `inspect --page credit` 只查看，不领不买。第一轮武库配额仅在原始识别任务全程无点击、货架和余额不变时支持一次 OCR 补救。补救仍必须经过原商品、价格和余额校验。报价或购买结果未得到验收时保留原记录和后续刷新门禁。

每次提交前创建共享游戏日的独占 attempt，会话、资源或任务失败均保留原结果。回调结束后仍要核对实际画面。部分完成时可在当前空闲画面审核后调用 `close --mode execute` 对应的 workflow 步骤，附 `--home-evidence` 与 `--partial-close-reason`。收尾只记录云窗口退出。

### 四号谷地：超额调度券兑换

打开 `endfield_cloud.py inspect --page tickets-valley`（附当前云帧和 `--execute`），首先确认谷地稳定需求页和实际调度券上限。若超过 3,000 万，只买「雅各布的遗产」，可按当前原价或折扣价，绝不使用正常额度或替换其他商品。按对话框精确余额算 `min(库存, (余额 - 上限) // 单价)`，小于 1 件、已售罄或上限/身份不明即跳过。

`scripts/endfield_valley_overflow.py` 是监督入口，须核对当前 1280×720 实机画面：`open --frame <货架> --xy <商品中心> --execute`，`quantity --frame <对话框> --xy <数量控制> --execute`，`buy --frame <最终对话框> --shelf <货架> --xy <确认中心> --balance <精确余额> --cap 30000000 --stock <库存> --price <单价> --count <数量> --total <总额> --execute`。购买前 Maa OCR 必须交叉验证商品、数量、单价、库存、总额和精确余额。购买后 `verify --frame <原始购买成功帧> --xy <奖励关闭控件> --execute` 核实实际到账，复查余额及剩余库存；效果不明时不再次点购买。此专项不改变其他商品或武陵规则。

## 本次实测范围

Windows 上已从源码构建 MaaCore、MaaEnd CloudShell 以及 Go/C++ 代理，并用少前 2 的上游安装器装配源码任务。已使用 CloudShell、CloudWeb 真实控制器和同提交的领奖节点完成一次云端日常领取，并独立检查游戏内活跃度变化。在已解锁的同用户 RDP 上，单条 prepare_game 命令从无 CloudShell 进程启动至帝江号大世界，正常返回场景截图；生产和线索快收分别核对了奖励页。好友余量及两个环境监测终端另经云端导航观察，同日原业务回执保留其实际执行路线。另在真实云会话中对两区运行 AutoSell，一个地区触线停卖，另一区的合格商品经监督调量并调用源码节点实际出售；核对了成功弹窗、库存减少数量和精确余额增量。源码调用覆盖与整套日常实机验收分别报告。个人回执、截图及账号配置仅保存在本地运行目录。

## 终末地云端：信用和自然理智

- 信用先领：按原生区域分别识别「收取信用」和「无待领取信用」，不识别不点击或刷新；领取后同时核对状态改变与余额增量。每架只买嵌晶玉、武库配额，以及至少减 75% 的协议棱柱和折金票。协议圆盘、协议圆盘组和协议棱柱组不在清单。每次只提交一个已审核商品；用 card_roi 和 item_name_roi 绑定实际单卡，棱柱和折金票还需卡内 discount_roi，购买弹窗独立核对商品、价格和余额，提交后核对实际扣款。旧「购买任意物品」与稳健刷新回退均禁用。无符合且可买的目标时，按 80/120/160/200 的现行价格、余额和每日信用预算逐次刷新；云端白名单商品不沿用旧 PC 的 400 单品价格上限，每次都重新审核四种商品。
- 默认 currency-highest 调原生 ProtocolSpace，T-Creds（锡币之祝）五级、单倍、自然理智、成功场数不限，不走库存检查、不吃药、不耗双倍许可。实机核对关卡和单次消耗，刷到理智低于单次花费才验收（审核字段 tier、reward、sanity_cost、sanity_remaining、single_reward_verified、evidence_sha256）；最高档未解锁、战斗失败或未到理智不足，不算完成，不自动降档。保留旧账本，不重放未知提交。

### 同游戏日补刷五级金币之祝

360 是自然恢复上限。现有理智超过上限时也可使用，单倍每场 80，不补体。每次 `currency-auto` 最多提交四场，Dot 预约也使用同一批量。逐批核实扣减，仍高于恢复上限时须精确吻合。还有余量时重新核对当前五级页面和上批回执后才能继续。

区域回收若仅到达对应区域入口即失败，核实原请求、前后帧、版本和同一任务的三条入口节点记录后，允许独立日常继续。该区保留原失败。只有新鲜同区采集提示仍明确有可收取项时，才允许从未提交的领取节点继续一次。补办回执绑定原件，缺证、未知提交或出现领取节点时不再收取。

`currency-auto --currency-count 2 --execute --home-evidence <当前云端画面>` 仅用自然理智单倍刷两次。不指定次数时按五级关卡的实测理智余额和每次 80 点计算。旧的已验收账本只用于审计，不阻止新恢复的理智；补刷独立记账，未验收的战斗仍阻止再次提交。换券前可用 `inspect --page tickets-valley` 和 `inspect --page tickets-wuling` 查看两区余额，不触发交易。

### 原生识别替代逐架人工判断

从当前已核对的云画面执行 endfield_cloud.py credit-auto --execute --home-evidence <PNG>。读取固定 1280×720 卡位；MaaFramework OCR 识别商品全名、在售状态、折扣与当前价格，Python 只执行白名单、优先级、余额、预算和刷新次数判断。点击与弹窗再次识别仍走原生 MaaEnd 节点。每次购后复核同卡售罄和精确扣款；刷新复核货架更新、次数及扣款；未知就保留原始回执停止。商品没有证据、不够钱、继续任务、不该重发的情况各自判定，不交 LLM 逐卡决定。同架同类首张使用原回执，后续按原始货位单独记录并累计预算。重新进店若已售罄卡移到末尾，只有余额、刷新次数、刷新价格、全架商品和顺序都吻合，且能唯一对应未售罄卡时才继续。任何不明均停手。credit-plan 只读识别当前货架，也可传 --home-evidence 在已存游戏截图回归，绝不提交动作。

currency-auto --execute --home-evidence <当前云帧> 封装原生五级出击、结算、返回钱本页和 Maa OCR 理智验收；出击结束不会单凭成功回调报完成。currency-check 可读取已经到达的五级详情页，不进行出击。

## macOS / Windows 浏览器只读取帧（独立入口，待现场验证）

`scripts/endfield_browser_capture.py` 只从已打开的官服云终末地网页保存截图，不启动游戏、
不发送输入，也不接入 Windows CloudWeb 的执行、账本或验收。使用独立 Chrome 档案，
不要为日常浏览器开启调试端口。示例端口如已占用，请选择一个空闲端口并在两条命令中保持一致。
两种系统使用同一个 Python 入口，只是启动 Chrome 的命令不同。取帧结束后关闭专用 Chrome 窗口。

### macOS

~~~sh
CAPTURE_VENV="$HOME/.venvs/maa-endfield-capture"
python3 -m venv "$CAPTURE_VENV"
"$CAPTURE_VENV/bin/python" -m pip install playwright
open -na "Google Chrome" --args \
  --user-data-dir="$HOME/Library/Application Support/EndfieldCapture/Chrome" \
  --remote-debugging-address=127.0.0.1 --remote-debugging-port=9227 \
  https://endfield.hypergryph.com/cloud
"$CAPTURE_VENV/bin/python" scripts/endfield_browser_capture.py --port 9227 --out /tmp/endfield-capture.png
~~~

### Windows（PowerShell）

在仓库根目录运行。下例使用稳定版 Chrome 的常见安装目录；若使用其他目录，请把
`$chrome` 指向实际的 `chrome.exe`。无需管理员权限，也不要给系统防火墙开放调试端口。

~~~powershell
$venv = Join-Path $env:LOCALAPPDATA 'EndfieldCapture\venv'
py -3.12 -m venv $venv
$python = Join-Path $venv 'Scripts\python.exe'
& $python -m pip install playwright

$profile = Join-Path $env:LOCALAPPDATA 'EndfieldCapture\Chrome'
$chrome = @($env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:LOCALAPPDATA) |
    Where-Object { $_ } |
    ForEach-Object { Join-Path $_ 'Google\Chrome\Application\chrome.exe' } |
    Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
    Select-Object -First 1
if (-not $chrome) { throw '未找到 Chrome。请将 $chrome 指向实际安装位置。' }
& $chrome "--user-data-dir=$profile" --remote-debugging-address=127.0.0.1 --remote-debugging-port=9227 https://endfield.hypergryph.com/cloud
# Chrome 打开官网后，再运行取帧命令。
& $python scripts/endfield_browser_capture.py --port 9227 --out (Join-Path $env:TEMP 'endfield-capture.png')
~~~

### 两平台的截图规则

- 识别到可见且已就绪的 `WelinkGameVideo` 视频或 Canvas 时，截取其网页区域并输出视口坐标。
- 未找到就绪的游戏画面时，自动截取**当前网页视口**，保留登录、排队等网页弹窗；不抓浏览器工具栏，也不滚动截长图。
- 如需在游戏画面存在时也保留周围弹窗，可传 `--page`。标签页不唯一、截图期间页面发生变化，或默认裁切模式下画面超出视口时停止。
- 截图只保存到指定的新文件，不提交、不上传。测试使用模拟页面和 CDP 回应，无游戏账号、实机串流或任务输入验证。

### 两区地区日常的固定入口

日活 100 不代表地区日常完成。进入已登录的 CloudWeb 后：

1. `python scripts/endfield_cloud.py regional-plan` 列出固定步骤、MaaEnd 入口和验收口径。
2. `python scripts/workflow.py step --game endfield --step regional-tickets --mode execute --home-evidence <当前帧>` 用原生导航和 OCR 分别抄取四号谷地、武陵的余额与界面上限。每读到一个区就保存当天的证据。中断后用当前帧重入同一命令，它校验原图和哈希，只补缺失或无效的区；当天两区已验收就直接返回。带「万」的余额仅作溢出检查，不能当交易报价或据此消费。
3. `inspect --page depot-valley` / `depot-wuling` 打开仓储页后，用 `inspect --page tail-list` 只进入「我转交的委托」。先通过 `tail-*` 检查/领取尾款；若共用跨区列表，实际币种以奖励弹窗为准，不能按入口归属或重复领取。随后逐五仓复查。按 `transfer-*` 订单账本预约，经确认的装箱采纳或白色快速转交可用 `regional-depot-submit --step transfer-<节点> --home-evidence <预约帧> --execute` 调固定 MaaEnd 节点，一次只发送一个已预约的控制；分别以报价/库存差额、已发单页面验收。材料选择和实际订单仍需监督。禁用整条自动运送回退；等待接单或派送不是尾款到账，提交未知不重放。
4. `inspect --page recycle-valley` / `recycle-wuling` 只打开采集提示，不领取。用 `regional-recycle --step recycle-valleyiv` / `recycle-wuling` 让 MaaEnd 读取任务提示、收取一次并重开该区作验收。新运行保存回收识别与奖励画面；同区收完后再次打开提示页可用 `regional-recycle-verify --step recycle-<地区> --home-evidence <收完后的采集提示PNG> --execute` 核对原任务和前后提示；未显示的资源数量不写。不存在可处理项只记观察；无法识别或待确认不能记已领。
5. `run --step environment-monitoring` 调原生监测。分别检查 `inspect --page outskirts`（城郊）和 `inspect --page marker-stone`（首墩），每处三张不同的卡都要显示已收录。补做前先核原始失败日志及当前卡片，已完成的绝不重放。
   - 仅六条路线都确认停在传送前、原任务已终结且原始导航复核通过时，才能在上述监测命令上加 `--resume-monitoring`。保留原失败，另存一次恢复回执。
   - 若恢复仍有已明确的地图或抵达拍摄点前的失败，逐卡检查原失败图和最新终端。只对已证明未拍摄、未领奖的剩余项使用一次 `--finish-monitor-maps`。未决、拍照后失败或缺失证据时不要重试。其他地区步骤可独立核验。
6. 先核对两区 `elastic-sell`，再检查 `elastic-buy`。卖出继续用原价格档，买入继续按 AutoStockpile 阈值，禁上传。购买结果加 `controller=CloudWeb`，每区记录 `purchases`，逐笔填写 `item`、`unit_price` 和 `quantity`，合计须匹配本区调度券扣减。没有成交时实核零数量和余额不变。
7. 四号谷地七种礼物逐种复核折扣、实际库存、单价与余额。按当前授权和执行限制处理。原价、售罄和余额不足走真实观察，其他受限折扣不能伪报原价。仓储委托、弹性交易及礼物不能相互抵扣。
8. `python scripts/endfield_cloud.py regional-audit` 展示两区回执、余额、仓储、回收、弹性交易、七种谷地礼物及监测，缺项退出码 2。综合审计包含这份地区报告，不用日活、进程退出或 MaaEnd 回调冒充验收。

上述 inspect/run 的实操参数沿用本页的 `--home-evidence`、按阶段需要的 `--review`、`--execute`。遇到不确定的已提交操作保留原账本，只检查、不重放。

#### 补做和验收边界

- 已实测两区弹性买入、未达条件不卖、逐种谷地折扣礼物和两处监测。礼物弹窗模式使用 `screen=purchase_dialog` 和 `exact_product_dialog_reviewed=true`，先选数量再审核。仅当物品、折扣、数量、余额、库存和总额均匹配时，才进入一次确认。逐件核对到账、售罄及扣款。
- 云端悬浮图标可能遮挡地区切换键。先移开指针、确认菜单可读，再从识别框右下角切换。传送识别只在监测任务内核对武陵地图、协议传送点标题和传送文字。
- 水竹铃在清波寨的石头窝内。自动路线卡在岩壁时，实景确认后沿带火把的石阶从洞口进入。栖云生态点需沿水边栈道绕行，穿过石阶到达池边。不得盲放旧坐标。只有对应拍摄目标打勾才拍摄，随后检查任务完成、奖励和两个终端的六张已收录卡片。
- 单独保存监督复核，绑定原始失败、补拍图、奖励图、两终端截图及审核时间。地区审计以 `verified_supervised` 区分现场补拍与原生完成。原始失败不改写，端到端自动寻路仍未完整验证。
- 五仓已实测受监督的装箱、报价、白色快速转交及待接单复查。完整自动选料、接单和运送未启用。原预约、失败、拒绝及未知回执都要保留。已生成报价只能查看原报价，不能重装。见[逐仓复核](#逐仓复核)。

#### 逐仓复核

1. 先核尾款、节点和现有报价。在仓储所在地区看材料详情。若角色在另一区，列表与「本地仓储」可能来自不同地区。遇到不一致，保持空箱，在正确地区重新取证。禁止用不同地区的数字拼成同一份回执。
2. 空箱检查通过后，装填前运行 `endfield_valley_transfer.py --transport cloud --node <节点> --reserve-fill --review <空箱审核文件>`。同一游戏日同一节点只建一笔订单。审核字段包括 `order_state=empty_box`、`filled_volume=0`、`control_text=选择要放入的货物`、`stock_basis=available_before_packing`、完整 `cargo_check` 和目标满箱件数。原图附上 `node_selection` 和 `item_identity`。只记录预约，不触发选料。
3. 只选择已核实的同一批材料。满箱后用同一订单号、原材料证据和新满箱帧执行 `--reserve`。报价节点会同时核对「下一步」文字、黄色底色、满箱数字及进度条。仅凭云端信号标志附近的图标不能提交。预约不允许重放。
4. 生成报价后检查原节点「查看报价」和同种库存。可使用同区未装箱仓的材料列表或在协议传送点打开背包，核对地区仓库的「产物」和物品详情。禁止用「万」缩写推算件数。核实同一报价后再依次 `--record-quote`、`--reserve-transfer`，每次提交均需当前操作者授权、原图和对应 CloudWeb 预约。白色转交后用 `--verify` 保存订单发布和等待接单证据。定金和尾款分别记录。
5. 默认要求库存净减少等于装箱数量。仅武陵赤铜耐压罐持续生产时，可在独立监督下保留原报价、同节点报价入口和三张递增库存原图。按时间顺序附上 `initial_bid`、`quoted_node`、`stock_list`、`first_detail`、`item_identity`。生产复核字段 `production_review` 必须包含 `listed`、`first`、`seconds_per_unit`、`box_value`、`packed_quantity_seen`、`same_quote_reopened` 和 `same_material_reviewed`。最末实读填 `stock_quantity`。限三分钟内可由两秒配方解释、且净减至少半箱的连续观察，保存实际净减和选中数。不能把净减当作确切扣款，或用此路径放行装箱前有冲突的库存。


### 周计划与信用异常

[每周理智计划](ENDFIELD-WEEKLY.md)提供离线预览。自动验收仍限已支持的金币关。

信用购买在商品确认页超时时，先核对原始前后帧、商品、价格和余额。仅限首轮信用折金票：在同一 attempt 的 .json 后缀位置分别使用 .review 和 .trace，前者为原始回执 SHA-256，后者为原始框架日志提取的完整事件数组。审核时必须证明只有一次点开商品且未确认购买。缺证、任务未终止或有额外操作时保留拦截。该审核只用于继续无关任务，原失败和信用购买拦截不变。
