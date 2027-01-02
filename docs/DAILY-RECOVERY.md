# 日常中断和活动空档处理

遇到并行启动、动态货位或补领问题，先看[补跑核对](DAILY-RECOVERY-NOTES.md)。

先读 [调度规则](SCHEDULED-DAILY.md)。保留原游戏日、派发权和全部回执，已提交、未知、部分完成都不可按空白日重跑。下面的命令仅说明已授权阶段的用法。读数、预约、提交、验收分开记录。

## 明日方舟芯片组周计划

在本机独立配置 `daily-coverage.json` 中将 `arknights.chip_packs` 设为 true 才启用。公开示例关闭。按北京时间 04:00 换日，2026-12-21 所在周为第一周，每四周重复。关卡按[芯片搜索开放日](https://prts.wiki/w/关卡一览/资源收集)安排。四周每组各占七天，双职业随机掉落，实际件数以结算为准。

| 周次 | 一 | 二 | 三 | 四 | 五 | 六 | 日 |
|---|---|---|---|---|---|---|---|
| 1 | A | B | D | C | A | B | C |
| 2 | A | B | D | C | A | B | D |
| 3 | A | B | D | C | A | C | D |
| 4 | A | B | D | C | B | C | D |

A 为 PR-A-2 重装、医疗。B 为 PR-B-2 狙击、术师。C 为 PR-C-2 先锋、辅助。D 为 PR-D-2 近卫、特种。

1. 查 `scheduled_daily.py audit` 和实际派发的 `natural_sanity_fallback`。已配置且在作战期的活动优先，商店延长期不算作战期。关卡关闭、尚未解锁代理或界面变化时保留现场。新活动必须先适配并配置。
2. 非战斗阶段沿用原入口。芯片单独使用已登录的专用 MuMu 实例，在最终领奖前取新鲜完整首页探针。检查当日已开放可代理、无在途理智操作和同日基础执行。禁止另跑一次基础队列。
3. 用带本地 OCR 依赖的 Python 运行 `scripts/runner.py --chip-home-probe <probe> --stage-reviewed` 预览。确认授权后用新鲜探针追加 `--execute`。按首页自然理智整除 36 计算场次，原版 MAA Fight 导航，不启用理智药、过期药或源石。当天只允许一批，不自动改关。
4. 用 `scripts/daily_coverage.py audit --game arknights` 核对原始事件。只有同关三星和二级芯片组物品 ID 一致才计入。少场次保留 partial。记录最后可见理智，不用理论扣费推断余额。

## 少前 2

### 蛋糕奖励已由监督者关闭

只适用于原蛋糕预约仍为 reserved、最后一次提交仍指向它、原生关闭凭据缺失且监督关闭与结果凭据齐全的同日情况。用原配置和共享运行根执行 `python scripts/gf2_cake_review.py --reward <当时关闭操作引用的弹窗探针>`。先预览，核实同一实例、时序、相同弹窗、奖励数和余额增量后，加 `--record` 保存独立复核。原预约保持原样，读取时显示 `reviewed_effect`。没有重新领取或补造原生关闭回执的步骤。复核不符时保留现场。

### 单盆收获和播种

**日常自动栽培**先读 `workflow.py plan --game gf2` 的 `garden`。本机获得授权后，将 `config.example/gf2-garden.json` 复制到私有配置目录。两个开关默认关闭，`enabled` 控制栽培，`close_when_idle` 控制任务结束后空闲关闭。新配置按原批次版本规则生效。

先核实烹调订单和原回执。从浇水订单进入「绿意栽培」，核对同一账号的培养页完整探针后运行一次：

~~~powershell
python scripts/workflow.py step --game gf2 --step garden-daily --mode execute --probe-proof <当前培养页探针>
~~~

此步骤从培养页开始，处理一盆。未成熟只按剩余次数浇水。成熟时核对同名收获和奖励弹窗，再经活动层确认空盆。可选三色堇、幽蓝美人、紫阳花和番茄。排除刚收获的品种和零库存。数量全部可见时优先数量最多的其他品种，同数按列表顺序。数量均不显示时选首个可用的不同品种。数量不全、收费、无法确认品种或出现异常时停止。禁止铲除、购买、施肥或重放。播种后检查新品种和栽培 0 天。只用原生 watering 浇水，回每日订单只领浇水一行，核对绿勾和指标增加。

**中断后**先查原执行记录。以下单步仅用于明确授权的接续，不能从头重复提交。

1. `python scripts/gf2_garden.py harvest --probe-proof <新鲜探针>` 只预览。看到盛放值 90、可收获及同名奖励后，才加 `--reviewed-free-action` 提交一次。核对奖励弹窗及空盆。
2. 在栽培页进入空盆，检查种子清单。用同一命令换成 `select --seed <品种>`，使用新的全帧探针。已选中时跳过选择。
3. 核对种子名、成熟产物、橙色边框和免费确认后，换成 `sow --seed <品种>`。等待动画结束，用新探针执行 `verify --seed <品种>` 核实同一株、栽培 0 天。每步只有加上述审核参数才保存，verify 不发游戏输入。播种过场黑屏后只复核，禁止再播。原始记录位于共享根的 `state/gf2-garden/<游戏日>/`。
4. 另有浇水授权时，按原生 watering 核对 0/1 到 1/1。返回箭头可用专用 `gf2-garden-back` 轮廓单步核实。每日订单按 `commission-rest-rewards` 单行领取和验收。早先不能浇水的记录保留，日常汇总另验时间更晚的原生浇水凭据。


- 回响计划第 8 格为自选。看到 `choice_required` 就保留，未建立预约。若旧预约已停留在未选弹窗，核实原会话及新鲜全帧后用 `mumu_guest.py cancel-echo-choice --game gf2 --probe-proof <probe> --reviewed-frame --execute`。仅识别七选一弹窗的取消键，必须返回同一可领行。已有取消提交时查原回执，禁止再点。
- 自主循环后保存当天同实例的每日订单要务绿勾和班组已完成页。用 `daily_coverage.py verify-duty --game gf2 --evidence <订单探针> <要务探针>` 复核。对尚无要务记录的项目，可在标准 `squad-duty` 的 already_done 观察中提供 `cycle_order_probe`，把两帧分别放入 screens.orders 和 screens.primary，后者同时为 probe_proof。先复核实际完成标记。保留未单独观察到的部署及掉落，不替代手动要务提交后的结果验收。
- 邮箱返回“无可领取物品或有道具库存达到上限”时只承认已检查，未证明清空或到账。禁止重领。使用固定版本内置 Python，避免载入其他游戏的 NumPy。

## 终末地

使用同时具备 MaaFramework 和本地 OCR 的 CloudWeb 环境。检查用 `endfield_cloud.py inspect --page <页面> --home-evidence <当前画面>`。导航和输入都需单独的 `--execute`。

- 监测先查 `acceptance` 的 recovery_candidates。室内作物、彩虹均已接取并追踪，且只在传送前超时，其余四卡已收录时，按[监测恢复](ENDFIELD-DAILY-SIX.md)用原 after.png 执行 `reconcile-navigation --step environment-monitoring --resume-tracked`，再用新图执行 `run --step environment-monitoring --resume-tracked`。不得重复接取。已确认的独立传送失败可以继续信用复核，监测仍需另验。
- `weekly` 只导航到每周事务。使用 `weekly-rewards` 领已完成项。`signin` 在唯一未读的签到行进入详情，需当天森空岛邮件、发件人和免费收取按钮。按本机 `signin_mail` 开关和授权用 `signin-mail --home-evidence <详情图>`。只认邮箱奖励与同一封信的返回状态，不删信、不填问卷。
- 两区回收独立识别地图。满屏稀有提示时向下检查一次，未见回收站或明确空列表时保留未确认。
- 用 `valley-cultural` 进入谷地人文物产，`daily_coverage.py` 的 gift-shelf 识别七个名称并核验售罄，购买继续按原单品报价。谷地溢出时用 overflow-card 核对实时货位。已获授权后 `endfield_valley_overflow.py open` 可省略 --xy。精确余额和价格仍以购买窗口为准。
- 五仓每仓先复核授权与空箱。`inspect-cargo --search-material` 仅按已适配货位查谷地胶囊或武陵惰气罐。出现库存冲突即停。按原流程预约、装箱、逐单核对 quick-quote。报价以 30% 定金、显示值及白色按钮交叉核对，尾款另验。不得点黄色自行运送。

## 蓝原

按 `ledger_review.seed_route` 单独列出受保护品种。已授权的家园批次使用 `daily --stage home-shop --stage home-refill-seeds --stage home-seed-priority` 预览。同日未决一律冻结。跨日仍保留原单，只有[明确配置的日限购](AZUR.md#栗栗花小铺每日买尽可购种子)可按新游戏日复核。货架完整且仅已知品种受保护时，安全退出商店后独立验收入仓和播种优先级，保留采购部分完成状态。无法识别品种时按 `pause_purchases` 暂停采购。其他日常须双帧确认安全页面后继续。新提交结果不明、存在其他未决或未清购物篮时保留现场，不重放。保持原有 STOP 和探索暂停。
