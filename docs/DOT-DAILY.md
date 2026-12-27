# Dot 日常与同日补齐

**先做只读检查。** Dot 负责唤醒与看图，程序按项目决定能否接续。原日常、补漏、新恢复的体力和待发消息分开处理。公用配置默认关闭，不注册任何定时器，不从 Git 取得账号授权。

- [线上指令草案](../config.example/dot-instructions.md)与[私有配置示例](../config.example/dot-recovery.json)
- [原有定时流程](SCHEDULED-DAILY.md)与[人工明确请求的补跑](DAILY-RECOVERY-NOTES.md)
- [运行边界](RUNBOOK.md)与[离线验证](VALIDATION.md)

## 先离线检查

在项目根目录用 Python 3.12 运行。第一条只读配置并检查草案中的关键标记。它不能替代对实际 Dot 日程、时区、客户端、授权和执行版本的核对。

~~~powershell
python -B -X utf8 scripts/dot_daily.py check --instructions config.example/dot-instructions.md
python -m unittest discover -s tests -p "test_dot*.py" -v
python -m unittest discover -s tests -v
python scripts/check_repository.py
git diff --check
~~~

识图用例按原项目使用现有的离线图像依赖和本机已准备的素材。未具备依赖的测试如实列出。测试禁止操作真实游戏、窗口或 ADB。不得以回调成功代替视觉验收。

## 启用前的交接

1. 在独立工作树验证候选版本。核对新旧任务、活动时限和每款游戏的授权。清理线上旧关卡、相反副本和不存在的命令。保留原提示与触发配置以备回退。模板必须配合本机已审核的启动、同步和报告约束使用。
2. 只有在获准上线、代码已进入正式 main 后，才修改本机私有配置和原 Dot 日程。首先验证 Dot 能两次唤起同一台电脑，只运行只读检查，不启动游戏。第二次确实到达才算接续可用。不能按需唤醒时，可在用户批准后改为 Dot 每两小时检查。两者互斥，不创建 Windows 定时器。
3. 每个进程显式绑定同一份 `MAA_RUNTIME_ROOT`、`MAA_CONFIG_DIR` 和现有依赖，必要时用 `MAA_GIT` 指定 Git。仓库、私有包装脚本和数据不能互换。新批次仍按已核准的保护流程核对远端并快进同步。程序另查工作树干净且本地 main 与 origin/main 指针一致，这不能代替联网核验。批次中不切版本。版本或本机规则摘要变化后停止新的执行权和操作预约，先验原结果。
4. 将示例复制到私有配置目录的 `dot-recovery.json`。绑定 `schedule_id` 和新游戏日 `start_game_day`，确认授权后设置 `enabled`。先保持 `followup_games` 为空，只验首轮，再按实测逐款加入 `arknights`、`gf2`、`endfield`、`azur`。保留原 `runtime.json`、`single_dispatch` 和各游戏阶段授权。关闭开关不会删除任何记录。
5. 只选择一条调度路径。没有接管已经开始的旧批次的功能。旧批次由原监督者交接，新游戏日才可启用 Dot 流程。Dot 管理的批次不能再用旧 `next` 或 `reported` 写入。旧的人工补跑保留真实请求检查，与自动接续互斥。在途情况不得用旧版本绕开。

## Dot 每次唤醒做什么

统一入口是 `python -B -X utf8 scripts/dot_daily.py`。以下命令都以它为前缀。只读查询不需要 `--review`。会写入协调记录的动作只接受 `--review <原运行目录内的 JSON>`。**此入口拒绝 `--execute`，不会点击游戏、调用战斗服务、发送消息或创建下一次日程。** 实时准入会用原有只读进程和实例探测。实际动作必须有单独授权，仍由已有专用适配器执行。

| 命令 | 如何使用 |
| --- | --- |
| `check` | 检查调度配置、活动冲突、芯片和武备计划。正式同步后再检查。 |
| `tick` | 查看当前游戏日、到期范围、等待原因、待发报告、`tick_id` 和建议复查时间。无执行权。 |
| `claim` | 绑定新鲜现场和本次快照。只接续本次返回的 `dispatch_claimed`。首轮取当日计划，补齐只看 `items`。 |
| `guide --game <game>` | 重新读取原生账本，提供复核顺序和停手原因。可用 `--screen anniversary` 等核对安全导航提示。无执行权。 |
| `reserve` | 补齐时按单项固化操作前证据和一次性意图。审核记录不会替代原生防重。 |
| `record` | 目标退出、控制器释放且证据齐全后封存五列表格。其他游戏可独立继续。 |
| `ack` | 真实送达后绑定回执。发送不明先核对原聊天，不重发游戏操作。 |
| `handoff` | 只处理往日被中断的 Dot 会话。原生核对完毕、目标退出并有独立交接凭据后，保留旧记录并解除跨日等待。 |
| `summary --days 10` | 只读按游戏日查看首轮、后续结果、缺报和人工介入，缺记录不自动变为失败或成功。 |

## 现场审查字段

所有私人文件留在原共享目录。时刻使用带时区的 ISO 8601。不要把示例布尔值当实测。每个写动作都要带原日程的 `schedule_id`。除 `ack` 和 `handoff` 外，提供 60 秒以内、同一游戏日的 `observed_at`。授权与占用状态在游戏执行前还要复查。

### 领取执行权

`claim` 提供本轮 `tick_id`、唯一的 `trigger_id` 和 `games`。标识用真实唤醒记录加本轮序号，重试同一请求保持原标识。重复调用先查看当前账本，不重新生成获派记录。

`games` 按游戏 ID 给出独立现场审查。确认 `user_active` 为假且 `controller_idle`、`account_checked`、`background_safe`、`session_verified` 均成立才可进入候选。复用已核实的专用进程还要 `owned_pid` 和 `ownership_verified`。冷启动须已验证 `cold_start_safe`。不知道窗口属于谁、前台有交互、用户正在操作或不能确认冷启动不抢焦点时，省略该游戏，不猜测。不要通过判断进程名或无人移动鼠标认定用户已交还游戏。

一次快照只写一次。调度返回的是获派范围，不证明游戏已启动或操作已生效。沿用原生启动检查，内存和控制权复核失败保留原派发。发生中断时先查 `tick`、`guide`、同一运行的 `run_id`、原 PID 和原生账本。不能确定启动是否提交时只检查，不再次启动。只要目标仍有未决提交，先查明，不能按“未点击”处理。

### 补齐单项

`reserve` 需要 `game`、`run_id`、`item`、上述该游戏占用字段（放在顶层）以及 `view`。其中 `view.evidence` 指向刚取得的原始画面或探针。非消耗补漏要求同一事项的 `verified_missing` 和 `no_submission`，同时通过原生防重。使用 `guide` 给出的专用审核入口，不把未知结果改成没有提交。需保留原预约的项目仍由原入口验收。

自然体力复查先读余额。够开战才申请 `reserve`。提供实际 `target`、`remaining`、`cost`、`natural_only` 和 `prior_settled`。下表只覆盖可审核的路线。未解锁、未适配或条件不符时不改关、不充值、不用药、不补券。提交前再次核对游戏专用原图和当前报价。

| 游戏 | 限制与原有入口 |
| --- | --- |
| 方舟 | `chip-packs`，按当前芯片计划核对 36 理智和实际可代理场次，活动战斗期不套用芯片方案。补批使用 runner 的新鲜首页探针，附 `--dot-intent`；已有上批时还须传 `--chip-makeup-of` 对应的上一笔摘要。只核实与当日关卡一致的三星和掉落。好友仅限原预约的零输入复核。 |
| 少前 2 | `breakthrough-sweep`，先核精研、循环结算、确认后返回及账号。原生结束标识不足以证明已返回。须核实 `cycle_verified`、`study_verified`、`highest_verified`、`return_reviewed`、`same_account` 与 `stage`。当前只支持已验证的异维构象 VII、20 点报价。新的 MuMu 预约 facts 带 `dot_intent`、`natural_only` 和原有报价字段，验收带同一意图、关卡、次数、余量和奖励图。严格保留版本门禁。 |
| 终末地 | `currency-highest`，五级单倍 `multiplier=1`，单次 80。核实原始货币本凭据。单条日活失败仅当完整事件链证明未点击才可复核，走独立日常列表入口，不重发原单条领取。先核尾款，先保五仓再做据点交易。 |
| 蓝原 | `weapon-dungeon`，仅对原初之流不超过 200 的确证未开打记录复查。重新读到严格大于 200，核实品种、`tier=5`、单倍 40、`manual_claim` 和 `multiplier=3`，单人自动战斗后手动三倍一次共 120。同日旧经验本与武备提交均须检查。保留探索 STOP 和突变选择现场。 |

### 记账和送达

`record` 提供 `game`、`run_id` 和 `receipt`。沿用 [原批次字段](SCHEDULED-DAILY.md)，要求真实 `checklist` 和 `progress_evidence`。另附以下字段。

- `outcomes` 将每个清单 `item` 映射到一项结果。项目 ID 必须唯一并与清单相符。正常用 `verified`；日期或资源限制用 `unavailable`、`insufficient`。本人选择用 `user_choice`。其余按证据填写 `not_started`、`no_input`、`in_progress`、`unknown`、`external` 或 `technical_failure`。不得通过删减未完成项提高完成率。
- 明确未提交且有独立复核入口的项目才能进入补漏候选。包括方舟 `friend-visit`、少前 2 的 `daily-free-box`、`dispatch-production`、`squad-daily-supply`，以及终末地 `recover-activity-rewards`。其他项目在原会话按专用流程处理，不把整个 partial 重跑。
- 体力项目按上表 ID 记录。已核实本次结算或体力不足时，`stamina` 另带实际 `observed_at`，可附实测 `full_at` 或经核定的 `seconds_per_point`。估计值只决定复查时间。没有可靠速度时按 `recheck_minutes` 复查；有可靠回满时间时预留 `lead_minutes`。蓝原已领后不再排期。
- 补充回执只列本次获派的项目。`settlements` 按 `intent_id` 指向本次独立验收凭据。方舟使用本批作战记录，少前 2 使用原验收中的结果图，终末地使用原生操作回执，蓝原使用三倍领取回执。提交后结果不明保留原意图，不重新预约。本人介入时填 `manual_help`，不计为自动完成。
- 未核实退出不能用 `record` 补写退出。遇阻先用原私聊如实汇报现场。每份正式报告用五列清单，逐项列出失败原因和实际活跃、体力、退出情况。蓝原单列奇波因子突变，未确认不能写未发生。

`ack` 提供原 `day`、`game`、`report_id`、真实 `message_id` 和 `delivered`。仅确认送达时填写。已确认不重复发送。旧格式报告只读提示，按原记录交接。往日 `handoff` 需原 `day`、`game`、`run_id`、实际 `evidence` 与 `read_only_reconciled`。没有独立核实不得交还。

## 验收与回退

从正式启用后观察十个游戏日。按原清单核对首轮自动完成率与同日自动完成率。分母是有可判定初报的适用项目，缺报数另列。人工补办不计自动成功。每个缺报、错过的唤醒、可避免的体力溢出都要对照 Dot 聊天和实际记录。模拟通过不等于锁屏、动态唤醒或游戏画面已经实测。

出现误点、重复提交、越权、用户接管后继续输入或误报成功时，立即停止受影响操作。关闭新派发开关，保留原始账本、未决和证据。只做可确认的收尾和送达核对。核实所有执行者已停止且旧入口能识别新记录后，才可从新游戏日恢复原日程。禁止通过删除状态、提前写成功或切回旧代码重复提交。
