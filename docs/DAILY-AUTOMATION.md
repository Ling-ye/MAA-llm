# Daily Automation 运行框架

MAA-llm 是脚本、操作技能、策略和回归测试的维护源；**运行目录只存本地配置和运行状态**。不需要再维护一套手工复制的脚本。不把账号、配置、账本、截图、日志或第三方二进制放入 Git。

## 统一入口

四款游戏的日常派发见[按内存启动](SCHEDULED-DAILY.md#按内存启动)。下列计划的展示顺序仅供查找入口。

在仓库根运行：

- python scripts/daily.py plan：只读预览，按明日方舟（MuMu）→ 少女前线 2（MuMu）→ 终末地（MaaEnd 源码 CloudWeb）列出入口。
- python scripts/daily.py status：汇总本地账本；可加 --game arknights|gf2|endfield。方舟保留原审计口径，终末地显示共享账本中的云端逐项回执；少前 2 使用新的 MuMu 验收，不采用旧 PC 回执。
- python scripts/daily.py verify-gf2：退出码 0 且 verified_complete=true 才代表完整。退出码 2 时看 blocked_items、next_review 和 unresolved_attempts。日活至少 80，20/40/60/80 四档全部实机已领；其他要求独立核对。在途、未解锁或本日没有可执行条件只能凭证据记为不适用，不能记为已领取。视为已满也不等于已关闭。
- python scripts/daily.py init：默认只预览；加 --execute 只是复制缺失的示例配置，绝不覆盖现有配置，不创建游戏账本、不启动游戏。

这个入口不执行游戏输入，也没有一键无人值守模式。执行仍用对应技能中的显式受监督入口。

## 使用同一份本地运行数据

~~~powershell
$env:MAA_RUNTIME_ROOT = (Resolve-Path "$HOME\maa-runtime").Path
python scripts/daily.py plan
python scripts/daily.py status
python scripts/daily.py verify-gf2
~~~

路径应是已存在的本地数据目录。没有设置变量时保留原有路径（仓库 scripts/ 下的运行文件，仓库根 config.local/ 下的配置）。设置后，数据留在指定目录，默认配置为它的 config.local/；已有独立配置目录可选用 MAA_CONFIG_DIR。统一入口的 --runtime-root 和 --config-dir 只作用于单次调用；调度器及所有运行和收尾命令建议共同继承相同环境变量。旧脚本没有自动迁移的版本不要混用。相对配置值仍以仓库根为基准，跨目录部署建议在本地配置填绝对软件路径。

| 本地数据目录 | 用途 |
| --- | --- |
| config.local/ | 本地设备、版本和授权开关；例子默认禁用执行 |
| state/ | 当日及当周回执、未知/未决状态、锁 |
| evidence/、runs/ | 图片及日志 |
| STOP | 保留现有停机信号，不移除以重试 |

## 从旧运行目录切换

1. 先备份并保留 **原** 运行目录，确认目标账号、现有未决提交、STOP、当天/本周回执和进程归属。不要新建一份空账本代替，也不自动挪动账本，因为有些旧回执引用原路径。
2. 使用日常正在用的目录作为 MAA_RUNTIME_ROOT。用 init --execute 创建缺失的配置骨架，再按 [入门](GETTING_STARTED.md) 核对并填写本机配置。仅改路径不会授权执行。
3. 先只读对比旧入口与仓库入口的游戏日、锁位置、MuMu 实例、关键回执及缺项清单；任何差异先排查，不重跑。检查 06:00 执行、09:00 汇报及其他未触发的一次性任务都不会用第二套可写账本。
4. 只在旧部署进程都退出并核实账本后，将执行入口改为 Git 工作区中的对应脚本。保留上一版本用于回退；回退时仍指向同一份数据。未验证旧部署与新代码兼容时，只切只读入口，不切执行。
5. 各款游戏分别核实进度与独立收尾证据。部分完成、当前不适用、未决输入和进程仍在运行是不同状态。按现场用户授权和技能处理，不以任务回调或退出代替业务成功。

更多细节：[三款游戏权限与操作](RUNBOOK.md)、[MuMu 检查表](MUMU-DAILY.md)、[恢复](RECOVERY.md)。
