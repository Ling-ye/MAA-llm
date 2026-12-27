# 日常补跑核对

[Dot 自动补齐](DOT-DAILY.md)使用单独启用的同日计划。下文要求本人明确请求的人工补跑保持原有条件，不得用自动日程标识冒充请求。

只补已确认没有提交的动作。已有提交且结果不清时，先查原截图、账本和原生回执。不要重跑整批。

## 并行开场

少前 2 的专用实例启动子命令是 `gf2_locked.py start-guest`，不附加 `--execute`。自动开场和手动接续均需同一套授权、会话、内存与原账本检查。

本机派发者可在取得新的单次派发权后调用 `scheduled_open.open_clients`，传入共享运行目录、原始派发结果和已核验的本机启动脚本。只对本组尚未启动且没有当日待复查动作的客户端发启动请求。预检、旧派发和已有实例不能重复启动。只有受信任的本机包装器能选择启用，普通预检及派发不操作游戏。

按游戏查看 `runs/scheduled-open-<游戏日>` 下的独立日志。进程号只代表请求已发出。先确认该游戏的启动进程结束和实时画面，再执行获授权阶段。内存不足、启动中断或窗口已存在时，复核当前实例后单独接续。不要删除日志重新派发。少前 2 的可选管理器关闭失败与游戏、虚拟机退出结果分开记录。

## 明日方舟

首页的英文标识忽略大小写。三位数理智用独立区域复读，两次数字一致后才继续。出现弹窗或进入错误页面时停止，核对有没有开战。

### Coordinator handoff for an explicit same-day makeup request

`scheduled_makeup.py` is a separate, supervised route for Arknights and Endfield.
Do not call the regular daily dispatcher for a game already reported. The user
request must be explicit, on the same game day and after the original review.
Use the actual local runtime profile, never an isolated/empty evidence ledger.

1. `python scripts/scheduled_makeup.py preflight --game <arknights|endfield>
   --request-id <actual message ID> --requested-at <actual ISO timestamp>`.
2. Wait for the original daily batch to have delivered all reports, all managed
   games/controllers to exit and memory admission to pass. Preview does not claim.
3. Change `preflight` to `claim`, adding `--original-sha <output SHA> --execute`.
   Only actual `dispatch_claimed` authorizes a makeup launch. Do not use the
   normal batch automatic opener. Use `launch --execute` with the same game/request
   arguments and without `--original-sha`; it rechecks memory and ownership, latches
   the single startup request, then uses the published `prepare_game.py` route.
   Review the live same-account state and use only independently authorized missing actions.
4. After exit verification create a fresh report with current progress, stamina
   and activity evidence. Change the command to `record --receipt <new local
   review JSON> --execute` (omit `--original-sha`). After delivering that report,
   use `reported --execute` with the same game/request arguments. Never overwrite
   the initial daily report or claim a second makeup for the same game/day.

The separate makeup journal blocks a second game until the previous makeup has
been recorded and reported. Inspect any interrupted claim; do not remove it.

### Explicit same-day Arknights makeup

Do not rerun the original daily. After an explicit same-day makeup request and actual
coordinator handoff, review the live dedicated guest again. For one additional chip
batch, use `runner.py --chip-home-probe <fresh receipt> --stage-reviewed
--chip-makeup-of <original daily chip journal SHA256>` (preview first; add `--execute`
only for the actual authorized stage). Same game-day rotation, complete original
drops, natural recovery upper bound, current guest evidence and an independent
non-replay journal are checked. No medicines or paid refills. The original journal
is immutable; `daily_coverage.py audit --game arknights` exposes the makeup result
separately. Inspect any uncertain makeup instead of launching it again.

For a friend reservation rejected before input, use `mumu_daily.py
recover-friend-no-input --game arknights --item friend-visit --review <fresh review>`.
Review the exact original receipt hash, fresh full home and task row 0/1, no other
input path, and absence of all dedicated friend latches. The original reservation
is preserved in history, and the recovered navigation still uses the existing
three-stage friend command. If any input latch exists, do not use this recovery.

## 蓝色星原

仓库里正在播种时，种子栏位可能移动。补种前最多复查五帧，要求相邻读数的栏位一致。数量减少时还要核对图标。补种后用库存增量或明确完成提示验收。

同日及跨日的未决购买都保留原单。订单键与完整商品标题一致时冻结对应品种，包括改价、不同包装和不同限购的同名种子。无法核实品种时暂停采购。购物篮或奖励弹窗仍在时不继续输入。新交易中断时停下核查，后续从双帧确认的安全页面接续独立日常。

用 `daily --stage home-shop-review` 预览小铺核对。已授权执行时只导航、读取两帧货架并退出商店，不选商品。核对时区分同名免费商品和付费多件装。原单跨日或今日限购未变都不能证明到账，也不能据此重购。见[蓝原小铺和关窗](AZUR.md#小铺核对和关窗)。

最后一个明确指定的日常阶段可加 `--close-window-only`。若只剩种子采购待核，双帧核实空闲场景后关闭绑定窗口，保留原单与冻结状态。遇到其他未决、突变选择、接管、弹窗、场景不明或 STOP 时仍停手。已授权返回指定地点的收尾继续使用原 `--close-on-finish`，两者互斥。

## 终末地

环境监测按时间范围检查同一份完整日志，超出大小限制时停止。满仓时，精选荞愈胶囊也可能出现在首行第二格。装箱前核对名称、单件体积、卡片和详情库存。

转交前要核对原生满箱请求和重新打开的同单报价。五位数定金避开票券图标，用三种缩放比例复读并与整行数字比对。发布后核对定金和委托列表，等待接单的尾款不计入到账。

补领日活后用行动手册的完整截图核对 100 分和全部五个勾选。保留先前的部分完成记录，缺少有效新证据时不升级结果。自然理智补跑逐批验收，单列余额和场次。
