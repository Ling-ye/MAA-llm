# MuMu 监督证据命令

## 调度室周档

本周派遣 25/25 后先查五个独立计时、前三档勾选和末档可领红点。仅末档预约使用 `tier=25`、`progress=25`、`confirm_xy=[637,827]`。动态底图导致点击前拒绝时，核实原提交键不存在，十分钟内可在同一会话使用新探针复核原图和当前画面，继续沿用原提交键。领取后同时检查奖励与第 25 档绿勾。派遣收取、重派和订单各自验收。

## 人形突破的动态背景

先确认最高可自律档。当前为异维构象 VII 且 VIII 尚未解锁自律时，附 VII 和 VIII 的 `stage`、`higher` 探针及准备页 `primary`，填写 `stage`、`runs`、`cost_per_run`、`cost`、`stamina` 和 `confirm_xy`。每场 20 点，次数与总价按实机核对。五分钟内允许在原实例刷新同一确认页，关卡、准备框和余额数字必须一致，沿用原预约提交键。其他布局保持原校验。

## 红枣茶确认与撤销复核

芝士烤土豆首份免费时，预约需在确认邀请页填写 `confirm_xy`。核对原配方、受邀人列表和黄色确认按钮后仅允许一次邀请。动态背景可变化，菜品、人物或按钮变化时停手。刷新探针不能获得第二次提交机会。

邀请已提交但转场黑屏时，先只读查看当前实例。仅在监督者已核实进入对应的用餐剧情后，用新的完整探针执行 `mumu_guest.py acknowledge`，理由以 `reviewed-meal-scene:` 开头并写清现场。原异常另存，提交键不变，禁止重新邀请。仍须核验加成和订单。

## 回响计划的自选奖励

进入自选页不代表领取成功。未经选择授权时保留自选，核对取消后同一档仍可领取。用 `mumu_daily.py defer-echo-choice --game gf2 --item echo-plan-signin --review <复核文件>` 记录待选择。文件需包括原始预约完整性值 `reservation`、监督取消回执相对路径 `cancel_path`、人工确认项 `reviewed_unselected_box_and_return`。仅限同一游戏日、同一实例，保留原输入和前后凭据。该项不计已领取，不再次派发。

免费红枣茶只接受已核实的 Lv4 配方、剩余一次、无费用提示的确认页。完整探针必须属于同一实例、进程和饮品周期。确认框、选中卡片、按钮和目标位置必须与预约一致。只允许框外背景变化。刷新画面沿用原预约提交键。领取结果仍须饮品加成与订单 1/1 两项证据。

只有监督者确认在发送前被拒、随后关闭原弹窗并回到制作页，才用 `mumu_daily.py review-cancelled-tea --game gf2 --item tea --review <复核文件>`。复核 JSON 提供原预约的 `reservation` 完整性值、`cancel_path` 关闭回执相对路径，以及已经实际核实的 `reviewed_free_tea_dialog_cancelled` 和 `reviewed_no_other_submission`。须有对应结果、关闭前后的同实例探针，且本期没有制茶提交。仅缺少记录不能解锁。

复核成功后 `reviewed_no_submission` 保留原预约历史，喝茶仍未完成。再次预约须在原会话重新看清免费次数和确认页。提交不明、身份变化、画面冲突或已复核过的预约均停手。浇水单项按[独立领取流程](MUMU-DAILY.md)使用 `commission-rest-rewards`，不要套用休息室订单的位置。

这里的命令不会安装、启动、登录、截图、点击、购买或关闭游戏。它们记录操作员已经看到的事实。不要把合成测试、预约、计划、无报错截图或原生回调记录成现场完成。

## 主题首页的好友访问

先核实没有在跑的商城或好友任务，以及当日访问未提交。在 1920×1080 官服 MuMu 首页用完整 guest 探针为 friend-visit 预约。对照每次新图选择一个阶段。

| 当前画面 | --friend-stage | 本次操作 |
| --- | --- | --- |
| 首页 | friends | 打开名片 |
| 个人名片 | list | 展开列表 |
| 已有好友列表 | visit | 进入首位好友基建一次 |

`python scripts/mumu_guest.py ark-friend-step --friend-stage <阶段> --game arknights --item friend-visit --reviewed-frame --probe-proof <当前完整探针>`

前两步的 visit_submitted=false 只表示没有提交拜访。先核对目标页再继续。最后一步独立核对基建、信用提示与日常任务。加载空白只补截图，unknown_after_submission 时核对原回执与当前实景，不重发。

仅原名片已打开且列表与拜访均未提交、原账 unknown、当前日常仍为 0/1 时，经操作者授权可用 mumu_daily.py recover-friend 代替 reserve 一次。复核旧名片结果图，提供新首页 primary 和任务页 daily，在原预约字段外提供 reviewed_receipt_sha256、navigation_only_reviewed=true、visit_task_zero_of_one=true。保留原账历史和名片记录，同日共享唯一 visit 记录。

仅识别已核对主题的「好友」文字、未选中的「好友列表」和选中该页时首位好友的基建图标。无任意坐标或社交操作。核实首位好友后再进入，逐步记录不可重放的输入。最终以好友基建、信用提示和余额核验。任何阶段探针异常、主题变动或未决输入均不重复，不能再次启动整个 Mall。

## 班组要务和活动奖励

仅适用于经监督复核的少前 2 官服 1920×1080 画面。沿用原来的逐项预约、单次输入和结果核实。原始提交凭据绑定到首次预约，换一张实时图不会产生新机会。

- 班组 `squad-duty` 仅适配每日要务 III、全部歼灭、原队 5/5。预约附 `stage` 和部署主图，记录 `stage`、`deployed`、`objective`。动态战场下仍须比对目标、部署数、战力、人物卡与作战按钮。验收战斗结果、奖励及绿色完成横幅。
- `squad-daily-supply` 逐行检查每日刷新「每日补给·五」。前两条都是要务时，第三行也须核对准确名称、来源与同一行领取按钮。`squad-duty-supply` 只取第一行委托触发「要务补给·一」。提交前全页仅允许倒计时数字变化，领取后核对本人的日志、实际奖励和绿勾。不要点领取全部，调度室产出旁的下箭头也会直接收取。
- 领完后列表会重排。若两份日补给跨天共存，先验证旧一份的原始回执。第二份需有超过 24 小时的倒计时，另有已勾选的原卡。两份要务补给则需同时看见两条原记录，以及领取后从两个红按钮变为一个红按钮和一个勾。只有满足这些条件才可分别执行 `squad-second-daily` 或 `squad-second-duty`。两项用私有配置 `squad_second_daily`、`squad_second_duty` 单独启用，调用形式见[补充任务](DAILY-COVERAGE.md#少前-2)。最后一份领取后底部按钮会消失，核对两条绿勾和个人日志的新增条目。
- `squad-duty-order` 与战斗奖励各算一项。核对该项已完成、每日指标 1/1 单行有红色按钮，记录 `label`、`progress`、`confirm_xy` 和 `orders_before`。核对领取后增加一项，以及奖励凭据。休息室优先使用实际标签「每日指标：休息室」。
- `gf2_calendar.py` 列出已支持的单项活动奖励。当期开放、同一页面且明确可领的免费项才可预约。前线召集令仅核对当前首行，按独立任务记录领取前后积分。列表改变先复读。600 档另验宝箱勾和奖励。荣光议程只领取当日高亮格。看到许可弹窗后，用固定内嵌 Python 执行 `gf2_reward_claim.py dismiss --item glory-signin --execute`，核实原预约和双文字提示。用返回的 `reward` 和同格领取勾验收，不使用获得的许可。没有支持的档位只记录。

### 巧思茶歇任务奖励

先在「其他途径」核实寻宝等独立来源，再回「获取蛋糕」。同日只预约一批 `tea-cake-earned`，尽量放在当日体力结算之后。核实可领取的各行和总量，跳过前往、助力和额外奖励。额外奖励会跳转网页，不消耗半夏券。领取后核对蛋糕奖励弹窗，使用固定内嵌 Python 执行 `gf2_reward_claim.py dismiss --item tea-cake-earned --execute`。只认原预约和双文字识别。验收绑定返回的 `reward` 与新任务页，检查蛋糕差额及可领取项已经清空。

### 周年奖励只读核实

定时报告说已领但缺少独立凭据时，用新的完整客端探针核实已领取标记。仅在有权限且没有未决动作时，用 `mumu_daily.py observe --game gf2 --item <键> --review <审核文件>` 留证。沿用完整审核字段和 `probe_proof`，不填写坐标。没有清晰标记则保持未核实。

- 对照 `supervised_review.reward_checks` 的 `event` 和 `objective` 原样填入事实。已领取用 `observation=already_done`，按清单核对前后条件、`prior_completion_visually_confirmed`、`claimed_mark_visible` 和整数 `price=0`。
- 荣光议程和回响计划另填当日 `slot` 与 `current_day_slot=true`，分别限制在第 1 至 7 格、第 1 至 12 格。已存在的预约仍须走原验收。
- `tea-treasure` 只核实「寻宝时间」一行的 `page=其他途径`、`progress=30/30` 和完成勾。蛋糕余额或单次拾取不证明寻宝完成。
- `agreement-free` 只核实霁色协约上排。记录 `free_row_only=true`、实际累计登录天数 `login_days` 和上排已打勾的序号列表 `free_slots`。从第一格到当天均须已领，最多七格。
- `celebration-gift`、`celebration-supply`、`reunion-poster`、`frontline-800` 和 `frontline-1000` 仅允许观察。两个宝箱还须填写整数 `points`。积分不足且锁定时填 `observation=ineligible`、`reason=insufficient_points`、`locked_visible=true`、`exact_ineligibility_visually_confirmed=true`，不填已领标记。积分增长后可重新核实。

### 危区探遗每日补给

先从「仓库」用 `daily_coverage.py read --game gf2 --page relic-warehouse --frame <本地原图>` 比较仓库空格和背包负重。空格少于五个时先查同类库存能否合并，不能仅按格数判定装得下。贸易站升级同时需要相应探遗深度和站内货币。回路的背包格数、负重上限不会增加仓库空格。整理后若仍满，保留物品。

当期活动在官服 1920×1080、深度 2 实测。先核对“危区探遗 → 索米的关怀”左侧每日补给。仅限深度 1 至 3，按北京时间 05:00 分日，04:00 到 05:00 暂停提交。若无资格或识别不符，不进入探索、不刷新、不使用右侧紧急援助。

1. 在当日共享账本查 `relic-daily-supply`。沿用下方完整审核 JSON 和全帧探针，`facts` 填 `event=危区探遗`、`page=索米的关怀`、`objective=每日补给`、实际整数 `depth`、`price=0`。使用 `reserve` 时需 `control=领取`，并核实 `current_free_reward`、`single_reward`、`current_exact_item_eligible`。
2. 只用同一预约探针执行 `workflow.py step --game gf2 --step relic-daily-supply --mode execute --probe-proof <探针>`。不允许指定坐标。原生入口核对标题、深度、每日补给及“领取”，当天只提交一次。
3. 明确出现五项道具后，使用固定的少前 2 内嵌 Python 运行 `gf2_reward_claim.py dismiss --item relic-daily-supply --execute`。只在原提交匹配且同时识别“获得道具”和“点击空白区域关闭”时保存奖励并关闭一次。
4. `verify` 需要原生关闭凭证中的 `reward` 帧和稍后同深度的 `primary` 帧。复核 `control=今日已领取`、`today_claimed=true`、`five_items_checked=true`。若进页时原本已领且无预约，只能用 `observe` 记录已完成。任何未决提交都须保留，不能补点。

若点击后仍显示黄色「领取」，先等至少 30 秒并重新取完整探针。确认同一补给、相同深度、五个格子未变且没有弹窗后，用系统 Python 运行 `scripts/gf2_relic_review.py --before-close <这个探针> --execute --record`。它只关闭补给页并从首页重新打开一次。七张原始画面和同一提交记录相符且仍可领，才记为 `reviewed_still_claimable`，保留原预约，禁止再领，允许继续无关项目。已有完整返回记录时去掉 `--execute` 只查证据。若有奖励、弹窗、状态变化或复核中断，保留现场。另查仓库空格和负重，不能仅凭余量推断失败原因。

## 回响计划和休息室订单

休息室单行订单滚动停止后，若首次在输入前被拒，先确认原提交键不存在。15 分钟内同一设备、进程和预约允许用新完整探针核对。订单页签和计数须与预约完全一致，整行只容许轻微渲染差异，新探针与实时行逐像素一致才可提交。沿用原预约键，已有输入一律不重发。

在已确认的 1920×1080 专用 guest 主页上，`gf2-activity-text` 配合 `--anchor 1075 981 1162 1031` 和 `--xy 1119 1001` 仅进入活动列表。委托沿用 `enter-commission`。休息室左上返回箭头可用 `gf2-rest-back`、`--anchor 30 28 110 102` 与 `--xy 70 65`。先确认当前整帧和确切文字位置，消耗和领取不使用这些导航探针。

下列流程使用原有 `reserve → mumu_guest.py tap --item ... → verify`，必须先看当前页面，绑定同一新鲜全帧 probe_proof。重复登录、余额变化、按钮移位或已有回执时停止。

- `echo-plan-signin` 单独核实「回响计划」，不能借用战前补给。按 plan 所列布尔项填入 event=回响计划、slot、price=0 和 confirm_xy。只领当前亮起的免费档位。奖励弹窗需先截图，明确显示点击空白处关闭时可用 `--anchor 810 908 1110 982` 的导航探针点一次 `--xy 960 945`。复核同 slot 已领取，附 reward 帧。
- `rest-room-order` 从每日订单的休息室「前往」进入并返回。仅限第一条为「每日目标：休息室」、进度 1/1、单项红色领取按钮的已审核布局。预约时填 label、orders_before 和 confirm_xy，验证用绿勾、orders_after 恰增一及 reward 证据。不得点相邻的情报购买、契合度或一键领取。

## 配置与只读输出

`config.example/mumu-supervised.json` 是禁用示例。复制到本地 `config.local/mumu-supervised.json`，只填已核对的专属实例 `vm_index` 与精确回环 `serial`，再按现有 runtime 规则启用具体游戏和允许游戏日。每款只能用自己的实例；PC 旧路径不是回退。终末地 Android 尚未验收登录和工作流，不允许写入。少前 2 使用 v2.8.6 的监督路径，不共用 PC 自动适配版本门禁。锁屏/未知时必须用 [guest ADB 探测](MUMU-ADB.md) 的当前 probe_proof，并绑定 screens.primary；尚未覆盖锁屏收尾。方舟已建立的 MAA ADB 路径保留当前版本和所有实际画面门禁。

- `python scripts/mumu_daily.py plan --game gf2`：项目、检查字段、允许跳过原因。
- `python scripts/mumu_daily.py status --game gf2`：每项当前周期的记录，状态为 unreviewed、reserved、verified、observed_already_done、observed_ineligible、unknown 或 blocked_invalid_receipt。达到活跃度目标不能代替其他项目。
- `python scripts/mumu_daily.py reserve --game gf2 --item <ID> --review <本地审核JSON>`
- 操作者再次核对当前画面，一次提交，结果核验用同样参数将 `reserve` 换为 `verify`。核验必须使用操作后的新截图。
- `observe` 加 `--review`：已完成填 observation=already_done。当前界面证据不足则停；仅确实不符合资格且命中 plan 中允许原因时，填 observation=ineligible 与 reason。该观察保留历史、不是授权、不会占提交名额。
- `mark-unknown --game gf2 --item <ID> --reason <原因>`：只用于已预约且提交/结果不明；保留原预约，禁止再预约或猜测成功。
- 使用真实 game day（北京时间 04:00 换日）；红枣茶的独立账本按菜品档案显示的北京时间 05:00 重置归档，顶层 day 仍填游戏日。04:00–05:00 不把同一次茶饮当两天领取，现场发现重置时间变化则停止。周项填 reviewed_period=YYYY-Www，并实际核对游戏周期和限购/领取状态。日历跨周不等于游戏重置。核对所有同日或同周的旧账以及 PC 实际状态；空账、换目录或换后端不授权重做。

## 审核 JSON

少前 2 邮件的「无可领取物品或有道具库存达到上限」只记录未确认原因。公告倒计时在领取期间从 58 分钟变为 57 分钟时，复核原始四帧，要求两个返回帧完全相同、仅倒计时末位变化、通知区域之外画面不变，并由原生识别确认提示。首次离线对比需要 Pillow。保留失败凭证，不再次领取，也不证明邮箱已空。

顶层字段：

- game、item、day、transport=mumu、package、maa_version、serial、vm_index、desktop_state（locked/unlocked/unknown）。
- 下列字段必须为 JSON true，且确曾独立现场核验：supervised、exact_mumu_instance_reviewed、adb_device、official_package_reviewed、decoded_fresh_guest_frame、no_unhandled_prompt、cross_transport_history_reviewed、correct_account_home_reviewed、expected_foreground_package_reviewed。
- 收尾核验已关闭应用时，用 correct_guest_after_close_reviewed 代替“应用在前台”两字段。
- 周项另需 reviewed_period、actual_weekly_cycle_reviewed=true，完成证据分别绑定具体周档或商品。
- screens 是角色→证据对象，必须含 primary，可另加 log、reward、deployment 等。各对象含 path（运行脚本目录内 evidence/ 的真实 PNG）、sha256、captured_at（带时区 ISO8601）。画面须五分钟内、可解码且 16:9；强制核验后置帧在预约之后、哈希不同。禁止用相同图片冒充两个证据角色。哈希只验证字节，不验证像素或语义。
- facts 放 plan 列出的精确布尔字段和所需实测值。预约须 current_exact_item_eligible；已完成观察须 prior_completion_visually_confirmed；不适用观察须 exact_ineligibility_visually_confirmed。保留所有前后值和相关截图，别编造未知费用、人力或奖励。关闭不是“各项均完成”。

明日方舟会客室单列 `reception`。缺线索时用 `observe` 的 `ineligible` 和 `reason: missing_clues`，在 `facts.missing_clues` 记录缺少的编号，如 `[5]`。交流中用对应的观察或验收证据记录 `exchange_remaining_seconds`，必须是正整数。会客室进驻、库存满、赠送按钮均不能证明已开启交流。

明日方舟收尾：`recruit-ready-hire` 检查四槽不剩已完成待聘候选人，不能用补招计时抵扣；`mail` 单独检查没有可领取附件；`daily-rewards` 和 `weekly-rewards` 各提供对应标签页的最新画面，分别核对可领档已清、已领档及锁定档。周常是每次收尾核对，不是每周只检查一次；锁定档如实报告，不计已领。开始领前核对现有账本，只有明确还有可领才预约，已领完可用观察；MAA 文本回调不是任何页面的现场验收。

少前 2 补充字段：

| 项目 | 现场事实 |
|---|---|
| daily-free-box | location=[商城,品质甄选,周期礼包,每日礼包]、product=每日补给箱、price_text=免费、price=0、paid_balance；预约限购日限购1/1、购买，核验日限购0/1、已售罄和 reward 帧，付费余额不变 |
| squad-duty-supply | location=[班组,补给,分配中]、product=要务补给·一、source=委托触发、独立 item_reference、claim_all=false。预约确认 selected_claim_available；验收另附 log 帧和同条绿勾 |
| dispatch-stored-puzzle | location=[委托,每日订单,调度室]、selected_method=快速取出调度室储存情报拼图；记录 stored、stamina、stamina_capacity、paid_balance。仅第一选项；非零储量且不会超上限。验收仓储归零、体力等量增加、付费余额不变 |
| dispatch-production | 同入口，selected_method=资源生产、price=0、记录 stored，并另附 reward 帧。先核对拼图和生产，再做突破扫荡；不是领取派遣/重派或周档 |
| weekly-free-box | location=[商城,品质甄选,臻品礼包,主题精选]、product=周周乐补给箱、price_text=免费、price=0、paid_balance。预约核对 limit=周限购1/1、control=购买、progress=goal；提交一次；验收同一周货项剩余0、付费余额不变及 reward 帧。相邻商品换位不是重试理由 |
| dispatch-weekly-* | facts.tier 必须精确匹配档位；实际周重置需复核，观察未解锁档不等于已领 |
| cooking | 预约：`recipe=芝士烤土豆`、`menu=常规菜品`、`recipe_control=下一步`、`final_control=确认邀请`、`first_serving_free_visible=true`、`fee_or_premium_prompt=false`、`cooking_task_progress=0/1`，另附 `recipe` 帧；主画面证据为最终邀请页。验收：同菜品/菜单、`cooking_task_progress=1/1`、`active_meal_effect_reviewed=true` 和 `meal_effect` 帧。不适用只接受实际「常规菜品」`regular` 帧，任务 0/1 及 `reviewed_menu=常规菜品`、`regular_first_free_unavailable_verified=true`、`standard_recipe_next_absent_verified=true`。档案「前往升级」或其他模式无材料不能证明。 |
| tea | 预约：recipe=红枣茶、recipe_level=4、confirmation_recipe=红枣茶、cost_reviewed_free=true、fee_or_premium_prompt=false、free_uses_remaining=1；另附 confirm 帧。验收：tea_task_progress=1/1、cup_active_reviewed=true、effect_type=饮品加成、effect_text=每消耗10情报拼图，可获取2~3数据链路，另附 drink_effect 帧。菜品加成、单独任务计数或制作后弹窗均不能替代。 |
| event-material | event=热寂悖论、stage=DF-1-5 于乱流中 V、material_mode=true；已知战斗截止后只观察，不替换活动 |

## 少前 2：仅当次授权的零体力活动

先在游戏里确认可进入的单关、费用、周期和票数。主线和旧活动凭据独立处理。物资日常仅使用当期已核实关卡，不能替代剧情或独立挑战。完成或未核实均不会自动转下一关。

1. 写独立的本地范围 JSON：`mode` 取 `event-stage` / `permanent-challenge`，`activity`、`stage`、`difficulty`、`cycle` 填当前画面精确名称或周期标识，`attempt` 从 1 顺序，`quota_type` 为 `first-clear`、`free-attempt`，另外授权用现有单张票才选 `existing-ticket`。同周期同关范围不要改名来重试；不同额度类型共用同一尝试标识，日常重置也不会解除已提交记录。
2. `python scripts/mumu_daily.py activity-key --game gf2 --review <scope.json>` 返回该尝试的 `item`。按正常 MuMu 核验格式填写 reserve，`facts.activity_scope` 放该范围对象；`facts.window_start`、`window_end` 为带时区已核实开放前后界限，需 `stamina_cost=0`、`stamina`、`quota_remaining`、`purchase_or_refill_prompt=false`、`explicitly_selected_current_attempt=true`。首通标为 `first_clear_pending=true`，额度 1；其他免费路径 `ticket_per_attempt=0`；票路径再填 `ticket`、`ticket_per_attempt=1`、`use_existing_ticket_authorized=true`。相应 attestations：`exact_activity_and_stage_authorized actual_game_cost_reviewed one_attempt_only no_auto_repeat no_refill no_purchase current_exact_item_eligible`。
3. `screens.primary` 是精确选择好、已核实一次点击提交的当前画面，也是 `probe_proof` 对应的全帧（无论宿主机锁屏与否）；另给当前 `screens.quota`。普通单关使用与该键匹配的受监督 `mumu_guest.py tap --item`，当期物资日常使用 `source-material-sweep`，且只接受预约使用的全帧、当前周期，以及事前核到确认按钮内的原图整数坐标 `facts.entry_tap_xy=[x,y]`。禁止换帧重放；如果选关还需要其他步骤，先在无消耗导航里走到就绪状态。
4. Verify 必须同范围、同费用、同窗口与同 guest，提供更新的全帧和独立额度证据；普通单关 `result=clear`（下述自律单独使用 `sweep-complete`）、`no_stamina_use_verified=true`、体力不减少（允许自然恢复），普通单关额度恰降 1，物资批次恰降所选次数，首通标记变 false，并明确核对 `same_activity_and_stage_result clear_and_reward_verified debit_and_quota_reviewed`。不明应 mark-unknown，不能跳过旧提交去下一次同关；下一次必须衔接旧核验余额并重新预约。结果不是客户端截图自动识别，到账判断由监督者负责。

### 天命终轨上篇物资自律

先看 `mumu_daily.py status --game gf2` 的 `review_before_input` 和 `opt_in_activity_scope.reviewed_material_batch`。仅在无未决且存在当期范围时核实 LF-1-5 后勤调度 V 三星、枷锁券库存及当场报价。用当日范围生成活动键，`ticket=枷锁券`，单次 1 张，最多 6 张。普通体力消耗必须为 0。验收时用 `result=sweep-complete`、`reward_name=真理法槌`，按每次 1000 核对总量、余券及体力。点击前失败的唯一恢复条件见[专项恢复](RECOVERY.md#少前-2-天命终轨物资自律)。

### 直播重连世界海历史凭据

每日范围增加 `game_day`（北京时间 04:00 切日，必须等于本次游戏日）；以下固定字段与历史凭证兼容：`{"mode":"event-material-sweep","activity":"直播重连世界海","stage":"KF-1-5 打榜任务V","difficulty":"物资模式","cycle":"2026-12-15T08:59:00+08:00","attempt":1,"quota_type":"existing-ticket"}`。关卡战斗于北京时间 2026-12-15 08:59 截止，兑换另至 12-21 04:59，兑换期不是刷关期（战斗期见[官方主题活动预告](https://www.taptap.cn/moment/873954188269193197?group_id=232066)）。选择已三星且具备自律的单关。另填 `ticket=真爱勋章`、`ticket_capacity=6`、`all_three_stage_objectives=true`、`exact_batch_authorized=true`、`selected_runs`（按当日实有券和页面上限，1–6；旧的不带游戏日的一次性范围仍最多 3 次）、`confirmation_title=自律准备`、`confirmation_control=确认`、`confirmation_enabled=true`，在最终确认面板预约，一次提交整批。核验填 `result=sweep-complete`，附 `reward` 帧和 `reward_name=粉丝点赞`、`reward_quantity`（每次 ×1000）。奖励弹窗不显示关卡或次数，须与预约时同关选定次数、所附结算画面及同活动票券扣量共同验收；额度必须恰减选定次数、体力不扣；禁止补券、改关、拆单重试或自动选择其他活动。普通单关仍只允许一次。

同活动「开播推流」单独核对：仅领取页面已达标且可领的任务，例如「决策构象」2/2，核验单条绿勾与对应「粉丝点赞 ×50」。北京时间 05:00 按页面实核重置；不把「军备解析」/「定向精研」当零体力项目，也不因以前用过体力而再消耗体力补单。非本自律凭证，不用扫荡扣券程序领任务。

### 直播重连世界海：剧情英雄和专用挑战不是一回事

活动「剧情模式」内的「英雄难度」与活动主页独立的「挑战模式」各有状态，不能互代。剧情英雄 `KS-1-3 白名单` 是观看节点：看到「观看」且本次无费用提示后才查看，按已授权可选「全部跳过」。以地图同节点完成勾、坍塌晶条 ×30 和下一节点 `KA-1-2 宝藏传说` 解锁独立验收；没有战斗、无需自律或活动券。同一章节的 `KS-1-4 小世界网络` 也实测为「观看」、首看奖励坍塌晶条 ×30、同节点完成勾并解锁 `KA-1-3`；观看节点可以解锁下一关，但不一定增加章节星数。只看当前开放时段、真实首次状态，不重开已结算的故事节点。官方提醒剧情关逐步开放：[版本更新公告](https://www.taptap.cn/moment/874001734479907023)。战斗关即使按钮叫「挑战」，也仍属其实际进入的剧情英雄模式；别把它记成独立挑战模式，也不能用无费用的剧情节点推定下一战免费。

实测剧情英雄 `KA-1-2 宝藏传说`：阶段按钮「挑战」，重新查看费用与队伍/助战，只在已有阵容或单独明确授权助战时继续；可用游戏内自动与 2 倍，动画按授权跳过。胜利后需要同关号和名称、三个目标分别亮起（获胜、8 回合以内、友方损失不超过 1），以及坍塌晶条 ×50；返回同一英雄图后同关完成勾、章节目标累加 3（分母 45）和 KS-1-4 解锁，不用通用完成弹窗推断三星。不自动回放本次阵容、助战或坐标。

对于已就绪可单次确认的该关，专项证据接受 `mode=event-stage`、`activity=直播重连世界海`、`stage=KA-1-2 宝藏传说`、`difficulty=英雄难度`、相同截止周期、`attempt=1`、`quota_type=first-clear`。前后都需要 `map` 帧、`chapter_objectives` 和 `chapter_objective_cap=45`。预约额外需要 `stage` 帧、`challenge_control=挑战`、`reviewed_story_hero_mode=true`、`team_and_any_assist_reviewed=true`；验收额外需要 `reward` 帧、`win_objective_credited=true`、`within_eight_rounds_credited=true`、`at_most_one_allied_loss_credited=true`、`reward_name=坍塌晶条` 和 `reward_quantity=50`、`same_hero_stage_complete_on_map=true` 和 `unlocked_stage_id=KS-1-4`，章节计数恰加 3。仍需完整普通体力／首通额度证据；脚本不做战斗、换队、助战选取或剧情自动化。

章节达标奖励是另一个入口：`热度排行 → 剧情模式 → 漫游小世界·二`，只点已显示 `KA-1-2` 1/1 且「领取」的单行，单项到账核对「粉丝点赞 ×500」和两个各 ×3,000 的奖励项。不要点「一键领取」，不改变未达标任务。此奖励不与每日「开播推流」或物资自律混账。

### 后续关和往期手动模式不可套用

- 剧情英雄 `KA-1-3 潜行模式` 已核到免费「挑战」。游戏内自动 3 倍实测获胜、坍塌晶条 ×50，但只完成两项：获胜、友方损失不超过 2；「不超过 1」仍灰色。只能记首通 2/3，不当三星，不从 KA-1-2 模板自动重打，不固定助战/坐标。
- 「往期活动 → 悖论操演·第十二期」的 `LP-1-1` 实见预设队伍、一回合手动战术题且自动按钮不可用。仅探索到入口，未验证通关；不进入通用自动战斗分支、不重放输入。常驻「遗珍回收 → 烬墟逸闻」另有路径，仅探索，不推定免费、领取或通关。

## 明日方舟：仅记录明确授权的短期活动代理

定时复刻策略见 [每日清单](SCHEDULED-DAILY.md#方舟复刻和满档奖励)。使用本地启用的计划时，预约仍走下列监督入口，额外填写 scheduled_rerun=true 和实测 reviewed_batch_limit。按计划核对关卡、单价、战斗窗口和当前可用自然理智。只有实机结算和理智变化共同吻合才验收。

可选项 sanity-event-stage 不属于默认关卡，不改 runner.py 的 TL-9 限制，不会点击、不调用 MAA Fight。只有当次明确给出关卡与授权时段，且核对游戏内**战斗**起止时间、精确普通关和可代理时才预约；活动商店关闭不是战斗截止。OS-7 是原生代理案例，不是配置、默认关或持续授权。

- facts：stage（明确普通关编号）、event、mode=native-auto-deploy、battle_starts_at 与 battle_ends_at（带时区，直接用游戏内战斗窗口）、sanity_per_run、planned_runs、natural_sanity_before、refill_or_retry=false；核对原有同日刷图记录与实际理智，按自然理智和 UI 批量上限设定次数，额外提供 event_window 截图。
- 结束后提供不同的新 result 截图，保留相同 stage/event/mode/时间窗，填 completed_runs 和 observed_sanity_spent。数量/费用不符或提交状态不明，留 unknown 和实测证据，不重开关卡。战斗窗口截止后不预约新动作；符合证据的同日已完成结果仍可核验。
- 不让临时活动、历史观察或战斗 cutoff 成为其他关卡的默认授权。

**UR-6 逐批预约**仅在本地已明确授权、启用 repeat_until_low 和 scheduled_rerun 时使用。第一批省略 prior_batch。每批 verify 用 primary 保存战后余额，用 result 保存结算，填写 sanity_after。若有可核实的自然恢复另填 natural_recovery，无法解释的差额停止复核。status 的对应项目 batches 汇总本日已验收场数、扣费和末次余额。exhausted 为真即停止。

仍够一场时先看本次实机，再以新的关卡与活动窗口证据预约下一批，facts.prior_batch 必须是已核验上批的 batches.last_batch。上批完整封存在同一账本 history 中，禁止删除或重置。历史 verified 仅表示该批已经结算。遇到过期、换日、身份改变、失败、unknown、reserved 或差额不明时不继续。

所有新账本存 `state/mumu/`、与旧执行入口共用本地 pipeline.lock；直接游戏操作仍由监督者确保同一时间只有唯一操作者。不要将状态、配置、证据、账号或实际收据提交至 Git。收据追踪过程，并不会将监督操作变成无人值守能力。

## 明日方舟逐槽公招补位

四槽各用一个按游戏日防重的项目：`recruit-refill-slot-1` 至 `recruit-refill-slot-4`。先按现有协议填专用 MuMu、官服包、当前日期、时间、截图哈希及通用监督字段。每个不同画面使用不同 PNG；`primary` 是基础画面，不能与其它角色重复。以下为附加字段：

- `reserve`：`screens.overview` 为该槽空闲总览，`screens.confirm` 为同槽提交前标签、9 小时及许可画面。填写 `facts.slot`、`slot_state: "empty"`、`same_slot_current_tags_reviewed: true`、`current_exact_item_eligible: true`、`paid_prompt: false`、`tags`（按界面顺序五个）、`selected_tags`、`duration_minutes: 540`、`permit_cost: 1`、`permit_count`、`lmd` 和 `quoted_lmd`（未显示龙门币支出时为 0）。代码用本机国服表核对选择并把表哈希与计算结果存到预约。无并行公招操作时，不要求先加急或提供加急阶段回执；旧审核 JSON 中的该字段不影响补槽。
- `verify`：新鲜的 `screens.overview` 及相同 `slot`、`slot_state: "running"`、`selected_tags`、`remaining_seconds`、`permit_count`、`lmd`、`same_slot_timer_and_cost_verified: true`、`refresh_or_expedite_used: false`。必须看到同槽开始计时，许可恰减一，龙门币符合报价。
- `observe`：用 `observation: "ineligible"`、`facts.exact_ineligibility_visually_confirmed: true` 和 `screens.overview`。进行中用 `already_running` 并填同槽计时；六星留空或许可不足用 `top_senior_hold` 或 `no_permit`，另附 `screens.confirm` 及同槽空闲、五标签、可见许可数。六星与在途的记录不可同日重开；仅许可不足且重新核验资格才可转预约。
- 预约只记账，不发送触控。提交不明用现有 `mark-unknown` 或保留待核的预约；不重试。四槽一起看总览，不以原 v2 完成回调代替验收。

## 少前 2 战前补给

1. 在官服专用实例复核完整画面、战前补给标题、当天档号和免费领取按钮。用装有 Pillow 的 Python 和普通全帧探针预约 `prewar-signin`，在原 facts 增加整数 `slot` 和原图按钮中心 `confirm_xy: [X,Y]`。仅支持已核对的 1920×1080 右侧领取列。使用该探针单次 `tap --game gf2 --item prewar-signin --reviewed-frame --probe-proof <探针> --xy X Y`。不使用导航锚点代领。
2. 点击前检查同一进程、完整活动菜单文字区、同一奖励行和红色按钮。若脚本明确产生点击前拒绝凭据，先保留原因并 `mark-unknown`。只有原证据和拒绝凭据完整且当日无签到提交时，独立原生阶段才可继续。拒绝不算完成。
3. 恢复时，人工核查原预检确实在输入前失败、同一账号当天同一档仍可领。用新探针及新的预约审核文件，增加 `facts.reviewed_preinput_rejection=true`，执行 `python scripts/mumu_daily.py recover-prewar --game gf2 --item prewar-signin --review <审核文件>`。它只重新预约一次，保留原单在 history。历史旧单也必须有原探针和完整输入记录。任何签到输入、未核实的点击或账号不明均不重试。
4. 按第一步绑定新预约点击。人工看清「获得道具」和「点击空白处关闭」后，保留弹窗证据。仅当该签到是唯一预约、当天同一实例和原提交坐标均匹配时，才可凭新探针 `--anchor 810 908 1110 982` 在 `--xy 960 945` 用 `--navigation` 关闭一次。验收提供同档已领取主图、`reward` 弹窗、同一 `slot` 和 `current_signin_claimed=true`。只有看见两张证据才能核销。
## 少前 2 周年入口

遇到节日贺卡等额外弹窗时核实返回结果并保留原导航记录，不能重按周年返回。班组作战部署页的橙色边界可能穿过目标文字。仅当完整白色目标文字的三档像素掩码均不变且背景变化受限时放行，战力、人数、人形和开始按钮仍独立核对。

少前 2 周年总览仅在标题、插画和返回箭头都已核实后使用 `gf2_locked.py exit-anniversary`。该命令直接操作游戏。每个进程和启动会话只允许一次，两帧主页一致才确认成功。主页至商城的 `enter-shop` 只负责导航，免费箱仍单独核价和验收。
