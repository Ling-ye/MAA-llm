# 终末地 / 少前 2 配置化日常

`scripts/workflow.py` 是监督式单步入口，不是无人值守的一键全清。终末地用国服云网页 + 源码 MaaEnd，少前 2 用独立 MuMu + 本地 ADB。两款游戏可[按内存并行](SCHEDULED-DAILY.md#按内存启动)，遇到进程冲突时保留现场。

## 改配置与预览

复制 `config.example/daily-workflows.json` 到本地配置目录（`MAA_CONFIG_DIR`，或使用 `--config` 显式指向副本）。JSON 中可以调整阶段顺序、货架周期、区域、商品和重试间隔；下游各游戏脚本仍执行自己的预算、账号、版本和同日防重检查。不会根据 JSON 启动任意程序。目标库存、物资交易和信用上限仍由原有专用策略文件管理，见 [终末地补充日常](ENDFIELD-EXTRAS.md) 和 [新版 MaaEnd](ENDFIELD-MAAEND-RELEASES.md)。

```powershell
python scripts/workflow.py plan --game endfield
python scripts/workflow.py plan --game gf2
python scripts/workflow.py step --game endfield --step recycle-valleyiv
python scripts/workflow.py step --game gf2 --step enter-commission
```

详情不确定时先预览；实际执行显式选 `--mode execute`，指定原来的 `MAA_RUNTIME_ROOT`，不使用空账本。终末地通过 CloudWeb 识别源码外壳，实际任务使用新的云端截图和阶段审核。命令、构建和核验步骤见[源码与云端运行](SOURCE-CLOUD.md)。

少前 2 的启动、进入标题、委托导航和关闭有固定指令。领奖、体力、调度、烹调等阶段由同日凭证预约和验收；未移植成安全动作的阶段仍需监督操作，`--mode execute` 不会代替这一环。例：`step --game gf2 --step tea --mode reserve --review <JSON>`；操作后再核对同一项的 `--mode verify`。 `--step verify-complete --mode verify` 核对今天所有必要项目。谷地三仓沿用监督报价和转交，不把装箱、发布、尾款写成同一步。

## 失败与恢复

- 只读核验遇到传输错误可有限重试。
- 写操作只有适配器明确回报 `retryable_pre_submission=true`、`submission_attempted=false`、`game_action_performed=false` 才自动再试一次。MaaEnd 前置连接失败还要确认临时实例已清理、没有新账本。画面失配需重新查看新画面，不能盲点。
- 提交后的 HTTP 超时、窗口消失、回调失败或其他未知结果，不重复领取、交易、消耗或开战。检查已落账的原尝试和游戏画面，确认完成可独立补凭证，不能清账绕过。
- 完成后的退出与部分收尾是两件事。部分收尾必须使用真实原因，不能记录成已完成。
## Windows 单开检查

用 `python scripts/workflow.py handoff --game gf2`（或 `--game endfield`）检查独占桌面交接条件。日常并行派发以 scheduled_daily.py preflight 为准。会话 ID 一致还不够：进程列表也必须看得见 Windows 桌面所属的进程。`unverified` 表示无法核实，不能据此启动；`occupied` 列出冲突的游戏或专用助手；`clear` 表示本次核实未发现已知冲突。检查不会自动关闭任何进程。

切换到少前 2 时，鹰角启动器单独存在、MaaEnd 经其本机只读接口确认无运行任务时，可以保留。终末地本体、MaaEnd 工作进程存在，或任务状态未知时，仍不切换。
