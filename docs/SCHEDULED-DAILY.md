# Scheduled four-game daily batch

终末地首轮沿用当前派发。按[七天日常](ENDFIELD-WEEKLY.md)的 `native_pipeline` 先执行 MaaEnd 和独立验收，再把未解决事项交给 LLM，审计后逐项汇报。补齐不触发新首轮。

采用 Dot 定时且需要当天接续时，先看 [Dot 日常与同日补齐](DOT-DAILY.md)。新流程默认关闭，保留原批次和人工补跑入口。两条路径不可同时派发。

北京时间 05:00 的监督批次按可用内存安排明日方舟 MuMu #0、少前 2 MuMu #1、终末地 CloudWeb 和蓝色星原 CloudShell。顺序只用于优先选择。全程使用同一份 `MAA_RUNTIME_ROOT` 和 `MAA_CONFIG_DIR`。调度器只派发计划，各游戏仍按已有授权执行和验收。

## 按内存启动

若本机派发器启用了[并行开场](DAILY-RECOVERY-NOTES.md#并行开场)，先查看返回的 `open_clients` 和各游戏日志。已提交启动请求时不要另开同款。蓝原仅登录使用 `daily --start --login-only`，不会执行武备或消费；确认进入游戏并释放控制器后再按计划接续武备。没有开场结果时仍按原流程核对派发和进程。

派发后的 `supplemental_checks` 给出[三款游戏的补充核验入口](DAILY-COVERAGE.md)。先查原账本、实时页面和当前授权，收尾用对应游戏的 `audit`。未达成、未确认和自选待处理须独立列出。

仅运行部分游戏时，给本轮每次 `preflight`、`next` 和 `wait` 传相同的 `--exclude-game azur` 等参数，可重复指定。筛选在内存分组前进行。继续使用原共享账本，已有派发和待交付报告优先。返回 `scope_complete` 后结束本次操作，未选游戏没有派发或完成记录。下次常规定时任务不加筛选参数。

需要不同的系统预留时，在本地 `launch-memory.json` 增加 `reserve_by_game_mib` 对象，键为游戏 ID，值为正整数 MiB。未列出的游戏沿用 `reserve_mib`。同组冷启动保留其中最高的系统预留，客户端成本仍按 `launch_mib` 累加。前 60 秒内的后续启动也遵守已预约的较高预留。

若明确接受某款游戏不受固定内存启动门槛限制，可在本地 `launch-memory.json` 配置 `"unrestricted_games": ["arknights"]`。默认空列表。指定游戏即使实际可用内存低于预留加估算成本也可启动，仍按估算成本扣减余量供其他游戏分组，内存未知时仍遵守串行规则；STOP、独立实例、控制锁和回执校验不变。

仅为一次云终末地单独启动调整预留时，可在该启动进程中设置 `MAA_ENDFIELD_RESERVE_MIB`。执行入口读取后即移除变量。批次预检仍按常规配置选择，其他游戏和后续常规启动不受该临时值影响。

先用 `python scripts/scheduled_daily.py preflight` 查看 `memory`、`waiting` 和可执行计划。只有派发者运行 `next` 或 `wait`。

- 每次选择都读 Windows 可用物理内存。默认给系统留 3 GiB，方舟和少前 2 各预估 3 GiB，云终末地和云蓝原各预估 1 GiB。全冷启动且四款均就绪时，可用 11 GiB 即可同时派发四款。可用 9 GiB 时会选择方舟和少前 2。已有可复用的游戏不重复扣预算，只有模拟器在运行仍需预估启动成本。
- 这些数值是起始估值。要调整，请复制 [launch-memory.json](../config.example/launch-memory.json) 到本地配置目录，按设备修改 `reserve_mib` 和 `launch_mib`。单位 MiB，均为正整数。已有定时配置无需修改。
- `ready` 对应一款，`parallel_ready` 对应两至四款。只启动本次获派且获授权的游戏，按各自回执收尾。未入选的游戏等该组交付后重新评估。没有可启动目标时，`wait` 每 30 秒复查，遇 STOP 或换日停止。等待不扣尝试次数。无法读取内存时优先复用一款，不能确认其它客户端已退出时不再新开。
- 各默认入口在发出启动请求前再次检查。为避免并发进程重复使用同一份内存，前一次启动后 60 秒内按实时可用量与预计剩余量的较小值计算。若返回 `waiting_memory`，该次启动请求未发出。保留已有派发，由原监督者等内存释放，重新核实原进程、会话、授权、STOP 和回执后仅接续未发出的启动。不得重放已提交或结果不明的动作。
- 同一游戏只允许一个控制器。检查空闲实例并收尾时也要持有目标游戏自己的控制锁；控制器忙或有未决提交时保留现场。两台 MuMu 的实例和 ADB 地址都必须不同。需要独占桌面的步骤等冲突解除再做，未知工作进程仍会阻止交接。不要通过关闭其它游戏或删除账本腾出资源。

## 定时入口与中断接续

调度服务的唤醒记录、同步脚本的版本和游戏回执要分开核对。先确认原任务的时区、启用状态、运行目录与最近一次触发，再用同步后的代码执行以下检查。脚本子进程设置的环境变量不会回传给父进程，每个新进程都应绑定同一配置和账本。不要从存放回执的目录运行历史脚本。

1. 用 `python scripts/scheduled_daily.py audit` 只读检查当天四款。可在 STOP 下查看。它不锁定批次、不启动客户端，也不确认报告送达。
2. 对照 `selected`、`active`、`pending_reports`、旧批次的 `cloud_pair` 和各款的原始回执。遇到 `review_error` 先查配置或原始文件。核实 `check_before_input` 中的提交。缺记录不能证明没点过。
3. 使用 `preflight` 确认实际客户端。只有负责派发的监督者运行 `next`。每次交接及中断恢复都先验原窗口、原进程和当天画面，按 `ledger_review` 排除已做、在途及不可重复操作。
4. 结束时再跑 `audit`。逐款对照已交付结果和最新原生记录。方舟用 `verified_today` 查看补做后的原回执，蓝原用 `production` 区分已排产与已产出，用 `activity_tiers` 逐档核对。仍有缺口时保留原报告，仅在获得授权并确认未提交后单项补办。

| 游戏 | 检查重点 |
| --- | --- |
| 方舟 | 原生公招、基建、商城和收尾领奖按各自的尝试记录防重。以当前 `rerun` 及游戏作战页为准。单独核实好友，结算后检查奖励满档。 |
| 少前 2 | `gf2_locked.py session-guest` 只读检查后台会话，`session` 仍要求真正锁屏。精研预约未核清时先查原结算和今日订单。收尾核对 `verify-gf2`、订单数和剩余体力。 |
| 终末地 | 同时通过云端日常与地区验收。排队保留原窗口，按原货位和仓库逐笔防重。 |
| 蓝原 | 仅精确匹配探索暂停标记时使用 `--while-exploration-paused`。保留 STOP，禁止巡查。已有体力本记录先复核，补查小铺、补种、补饼、免费礼包和旅记，家园结束后再核日周活跃。 |

## 同日重复触发

示例配置已启用 `single_dispatch`。已有本机 `scheduled-daily.json` 的用户可在顶层设为 `true`。北京时间 04:00 换日后到 05:00 前只允许预检，`wait` 会等到 05:00。首次 `next` 或 `wait` 在原批次锁内同时记录选择和执行权，返回 `dispatch_claimed`。预检不授予执行权。单款已派发时返回 `dispatch_in_progress`，多款已派发时返回 `parallel_in_progress`。第二个调用方只能复查，禁止再开游戏或重放输入。报告待送达时优先用原清单。中断后由原监督者核对进程及单项凭据再接续，不重置执行权。此选项不授予任何额外游戏权限。

## 后台日常与当日补查

先运行 `python scripts/scheduled_daily.py preflight`。模拟锁屏时仍读取实际会话状态，使用 MuMu 客户端 ADB 或专用 CloudShell 的 PrintWindow 和 PostMessage。禁止切到前台键鼠、桌面截屏或旧版 PC 适配器。保留会话实际的 locked、disconnected、unlocked 状态。后台验证不能替代真实锁屏验收。

`batch_complete` 只表示四款游戏均已记录并交付。若返回 `incomplete_games`，打开 `status` 里的原清单，核对各游戏账本。只在有补办授权和未提交证据时单独处理，已交付的批次不再派发。活动过期、资源不足、售罄、未解锁与提交未知分开记录。

- **方舟**　直达信用页不包含好友访问。主题首页可能把原生好友入口识别成界面配置。核实原 worker 已停止且只有导航事件后，在原 friend-visit 预约内，通过专用 ADB 逐帧审阅「好友 → 好友列表 → 已有好友基建」。保留基建名称、奖励和余额，禁止为补访再跑商城。
- **少前 2**　[按独立预约处理回响计划和休息室](MUMU-EVIDENCE.md#回响计划和休息室订单)。记录订单完成数与活跃奖励，已领满活跃仍可能有免费遗漏项。
  按[补充任务](DAILY-COVERAGE.md#少前-2)逐项处理 `supplemental_checks.actions` 已启用的条目。优先看临近截止的活动，再查每日和周期订单。首领目标、种植档、两类班组补给、成就、前线与征讨悬赏都需回到对应页面验收。运行 `daily_coverage.py audit --game gf2` 后保留未处理项和失败关号。同一游戏日剩余派遣未到时，保留倒计时，不能代记领取。
- **蓝原**　先预览计划中的 opening_command。核实原会话和授权后，日常专用模式保留探索暂停。实际执行必须确认 `weapon-dungeon` 写有挑战或体力不足的跳过记录。体力未超过门槛时保存当时的委托画面，并将跳过原因绑定到同日回执。缺失记录时不能仅根据最终体力推断开场状态。见[家园识别和恢复](AZUR.md#家园识别和恢复)。
- **终末地**　按[云端排队和登录](SOURCE-CLOUD.md#云端排队和登录)保留仍在排队的原窗口，识别到进服后单独计时。认证失效由本人处理。官方启动期间仅当同时匹配「连接服务器超时」「退出游戏」和「重试连接」时，可在同一任务中点一次原窗口的重试连接。业务提交和交易不走此恢复。换窗、黑屏和 STOP 仍拦截。超时时保留窗口，核实排队及任务终态。见[报价失败复核](SOURCE-CLOUD.md#报价失败复核)。仓储按[逐仓复核](SOURCE-CLOUD.md#逐仓复核)处理，先预留选料，再预约生成报价和白色转交。需当次授权和监督。

## 方舟复刻和满档奖励

仅在本地授权后把 config.example/ark-rerun.json 复制到运行配置目录并启用。用 scheduled_daily.py preflight 或 mumu_daily.py plan --game arknights 核对 rerun。示例默认关闭，其他游戏沿用原清单。

- 「未许之地」复刻限定普通 UR-6 交叉航线，主要掉落聚酸酯组。[作战时间](https://ak.hypergryph.com/news/4912) 为北京时间 2026 年 12 月 16 日 04:00 至 12 月 26 日 03:59。到截止时间即停，不沿用商店开放日期。
- 复核代理可用、每次 21 理智、同日账本和在途情况。[监督预约](MUMU-EVIDENCE.md#明日方舟仅记录明确授权的短期活动代理)后，每批按实际理智可打次数与实测代理上限中的较小值发起。默认只允许一批。明确授权后本地启用 repeat_until_low，逐批验收并重算，直到实测不足 21 理智。出现失败或不明结果时停手。不补体、不自动切换关卡。
- [好友三步](MUMU-EVIDENCE.md#主题首页的好友访问)逐步核对，只有 visit 进入基建。好友与作战后，分别收完日常和周常新解锁奖励。日常以「报酬已领取」为满档证据。未满时核对可免费完成的目标，不能以暂时无可领取替代满档，也不花源石或额外强化。

### 方舟每周检查与理智上限

weekly_review 按北京时间周一 04:00 切换。last_day 表示本游戏周的最后一天。剿灭要看当周合成玉实收和上限，阶段奖励、周常和特勤单列。临期药先看实际到期倒计时和库存，只按当前操作者授权处理。周检查清单不授予战斗、代理卡、补药或付费权限。

收尾按实机填写 stamina.remaining 和 stamina.max。理智达到或高于上限时报告标出自然恢复暂停，超出量不推算额外作战次数，不改变本轮消费和防重上限。不能从一次代理完成推断理智已消耗完毕。

### 方舟限时活动检查

在本地 ark-rerun.json 开启 review_events 和已审核的复刻计划，才在定时预览、审计及分派中列出 event_review。该清单只供监督核对，不会代点或授予编队、消耗、兑换权限。示例默认关闭。以北京时间和游戏内实际开放状态为准。

1. 登录时先核对限时签到和各活动入口。12 月 23 日 03:59 前检查[星星不愿入睡](https://ak.hypergryph.com/news/4913)的白日梦集、星光集市。关卡已经关闭。
2. [未许之地复刻](https://ak.hypergryph.com/news/4912)先看浮空舱检修单，再看蚀刻章。旧三星会继承，复刻任务重新计数。仅在另获授权后根据缺项处理天空生活展会普通关、逃离哥伦比亚 EX 和突袭。普通与突袭分别核验。按[检修单](https://wiki.biligame.com/arknights/未许之地复刻)检查 UR-4 招募、UR-5 至 8 三星、EX 普通八关、EX-8 突袭和累计 10、25、40 次，教学不计入。失败先复盘，不盲重试。再按当日计划处理剩余理智。
3. 战后查新进度、领取固定奖励。平流层售楼处只核对天空氧气瓶，星光集市只核对小仙女的赠礼。兑换需要额外授权并逐笔核实货物、数量、单价、前后余额和库存。自选保留。12 月 26 日 03:59 停止本期作战，12 月 30 日 03:59 移除复刻检查。最后分别核实日常和周常。
4. 当日审核 JSON 的 event_pages 用实际页面名称作键，每页写 reviewed 布尔值和 evidence（共享运行根下 evidence/guest 中的当天独立 PNG 相对路径，保留对应同名 JSON 探针）。缺页、复用同图或未复核不能报完整。逐项清单另写领取结果、未解锁、余额不足和任何不明提交。报告校验原探针的游戏、实例、前台包、游戏日、图像解码和哈希。仅作为当日验收证据，不能用作新操作的实时输入凭据。照片完整性不等同于领取成功。历史报告保留，复查不重新分派。即使本次为 partial 也列当前关卡回执缺口。award_attempt 为 unknown 时只核对原回执和实际奖励页，不再发起原生领奖。新游戏日如主题首页无法导航，先核实日常任务页再用 final-awards 的 --page-probe。

## 中断后先看什么

| 现场 | 先核对 | 允许的下一步 |
| --- | --- | --- |
| 方舟打开名片后暂停 | 原名片结果、任务 0/1、是否已有列表或访问记录 | 只有确定没拜访才按 [三步核验](MUMU-EVIDENCE.md#主题首页的好友访问) 恢复。动态头像不作为身份依据。 |
| 少前 2 自律确认页仍在 | 当日券数、完整日志、未点击审核与当前关卡 | [LF 专项恢复](RECOVERY.md#少前-2-天命终轨物资自律) 保留首笔原账。未核实不再提交。 |
| 云终末地显示排队 | 是否原窗口、排队提示及退出控件 | [按阶段等待](SOURCE-CLOUD.md#云端排队和登录)，不重复开始。 |
| 结算后跳到其它页面 | 原任务结束状态、余额与实际到账 | 只复核终态。原任务已提交时不再次出击或购买。 |

## Route selection and cloud supervision

1. Start with `python -X utf8 scripts/scheduled_daily.py next`. For `ready`,
   supervise the returned game. On `parallel_ready`, the caller owns the
   selected plans in `games`. Run their authorized stages in separate
   processes concurrently. Keep one input controller per game and review each
   game's fresh frame and ledger before its next stage. Use the verified
   CloudWeb and AZP windows, including for background input. A stage requiring
   an exclusive desktop (such as the Valley overflow checkout) can finish after
   the other client exits. If just one cloud route is ready, run it normally.
   `preflight` previews this selection. Only `next` or `wait` reserves it.
2. MuMu checks its configured instance and serial, using ADB for a running
   Android guest. Each cloud game checks its own CloudShell and needs a readable
   client frame to reuse it. Both cloud routes accept a verified original desktop. With the local
   `cloud_desktop` profile set to `verified-rdp`, a locked console, a locked
   RDP session or a disconnected original session can launch under the same
   user after the shell and session checks. Do not start a second shell when
   an existing window cannot produce a frame. A cloud game that cannot proceed is listed in `waiting` while the
   batch checks the other games. Reconcile existing game receipts before acting
   on a reselected game. STOP and active automation workers still take precedence.
3. If `next` returns `waiting` with no eligible game, run
   `python -X utf8 scripts/scheduled_daily.py wait` in the same runtime. It polls
   for a ready route, releases the batch lock between checks, and stops on STOP
   or at the game-day boundary. Desktop readiness checks do not consume gameplay
   attempts. A repeat call during an active group returns
   `parallel_in_progress`. Check the original workers and each remaining
   game's receipts before resuming interrupted supervision. Keep an explicit
   exploration pause in place when using Blue's scoped daily option.
   Pass the same profile to the AZP runner. For a cold daily start, include
   `--start` on the first authorized stage. Wait for a readable window and
   actual game recognition before continuing. A lock alone does not require
   reconnecting. If the waiting process itself is in a different user session,
   rerun `next` from the restored desktop with the same runtime and config.
4. Capture progress, remaining resource and reward dispositions before exiting.
   Use the selected game's verified cleanup. To close a reviewed idle client,
   use its own receipt and call
   `python -X utf8 scripts/scheduled_daily.py close-idle --game GAME --receipt REVIEW --reviewed-idle --execute`.
   For MuMu use the sealed `mumu_guest.py` probe from the same focused game and VM.
   For a cloud adapter use its current idle screenshot PNG. Endfield uses the
   existing CloudWeb close. After egg hunting, Blue's reviewed close returns to
   the 森彩灵蝶 boss teleport in 新芽山谷, applies the highest unlocked difficulty for
   that map, verifies the landing and difficulty, then closes the bound CloudShell.
   For a scheduled run authorized only to close the idle Blue window, add
   `--window-only` to `close-idle --game azur`. This checks the same PID, current
   frame and pending journal, then closes the window without navigating in game.
   The supervised daily CLI can perform the return and handoff with
   `daily --stage return-morphole --execute --close-on-finish`. An active
   battle, user interaction, pending transaction or rare sighting must be
   reconciled under the target adapter's own rules before cleanup.
5. When the selected client exit is verified, use
   `python -X utf8 scripts/scheduled_daily.py record --game GAME --receipt REPORT --execute`
   with the local review JSON below. Deliver the report, then acknowledge it
   with `python -X utf8 scripts/scheduled_daily.py reported --game GAME --execute`.
   `next` and `wait` return a pending report before selecting another game.
   Wait for running input workers to yield before coordinator cleanup or
   recording. Each game requires its own exit and evidence. Record and
   acknowledge games in any order. A blocked or partial result belongs only
   to that game. Upgrades preserve in-flight selections and old cloud pairs. Each recorded game is excluded from further selection that game day, even
   when an earlier game was deferred. `status` reads the current journal.

Apply existing resource limits and the three-attempt limit to gameplay. Resolve
ambiguous results before retrying. The Blue manual checklist includes overworld
egg hunting. Record coverage, gaps and confirmed pickups, and report unchecked
areas as pending. See [the offline egg route checklist](AZUR-EGG-ROUTE.md).

## Result table

Use the [five-column checklist](RUNBOOK.md#游戏任务的最终汇报) for every game, including a single request, a blocked start or an interrupted run. Send the table in `report` after recording. If exit is pending, report the actual state directly and leave the journal open. Preserve the original delivery acknowledgement rules.

Include one `checklist` item per reviewed task. Use an empty string for an unused cell. Give each unfinished item a reason. Any outstanding item downgrades a complete review. Older receipts without this array still render from `actions` and `progress`. Preserve all original proof fields. The standalone offline renderer accepts just this array. [Blue's weapon rotation](AZUR.md#武备轮换) and post-claim mutation check use the same daily journal for scheduled and manual runs.

## Review example

Use real in-game evidence: native MAA business-state receipts and current
screenshots. A successful process exit or generic callback is not an in-game
reward receipt. The coordinator validates freshness, shared runtime containment,
proof hashes, and the report contract; it does not OCR or certify the
supervisor's interpretation of arbitrary review artifacts. Never report an
unmeasured value as 0. Use `null` for unknown remaining stamina and
`unknown` for unobserved reward status, omitting that field's evidence.
For a verified X/Y reading, supply both remaining and max; omit max if the current capacity was not readable.
An incomplete reward tier, an unknown result, or unverified stamina cannot be
recorded as a complete daily. Run receipts stay local.

```json
{
  "schema": 1,
  "game": "gf2",
  "game_day": "2026-12-05",
  "reviewed_at": "2026-12-05T05:56:00+08:00",
  "attempts": 1,
  "status": "partial",
  "actions": ["领取邮件", "自主循环结算"],
  "progress": "意趣事件下一档未解锁；日常活跃已领齐",
  "checklist": [
    {"item": "邮件", "detail": "领取免费附件", "completed": "已领取", "unfinished": "", "reason": ""},
    {"item": "自主循环", "detail": "检查意趣事件", "completed": "本轮已结算", "unfinished": "下一档", "reason": "尚未解锁"}
  ],
  "progress_evidence": "evidence/gf2-cycle.json",
  "stamina": {"remaining": 18, "max": 240, "unit": "情报值", "evidence": "evidence/gf2-stamina.png"},
  "activity_rewards": {
    "status": "claimed_all",
    "detail": "80/80，奖励已逐档核实",
    "evidence": "evidence/gf2-daily-active.png"
  }
}
```

Offline tests: `python -m unittest discover -s tests -p test_scheduled_daily.py -v`.
