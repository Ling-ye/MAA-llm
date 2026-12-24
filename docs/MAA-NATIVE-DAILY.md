# 方舟 / 少前 2：原生 MAA 优先

区分「上游有节点」「项目已接入执行」和「终态有证据」。上游任务存在，不表示可以整组开启，也不表示返回成功就等于目标达成。锁屏仍使用各自专用 MuMu ADB 实例。

## 决策链

1. 脚本先确认授权范围、游戏日、实例身份、STOP 和待定回执。
2. 用固定版本的原生任务及识别节点执行。标签、资源限制、受保护分支用配置或脚本；不用 LLM 逐帧选择坐标。
3. 绑定任务 ID、阶段和当天账本。动作回调、资源/奖励的实际终态与整个日常的完成状态分开；不能用通用完成事件或截图存在证明业务成功。
4. 无法识别、资源不足、原生分支不匹配或提交不明时，保留证据并停止该项；仅继续已证实互不干扰的工作。正常路径不回退到 LLM 猜坐标。
5. LLM 负责异常排查与汇报，不逐项重做软件可以完成的判断。

| 游戏 | 固定版本能力 | 边界 |
| --- | --- | --- |
| 明日方舟 | MaaCore v6.22.0 原生 Fight、Recruit、Infrast、Mall、Award 与细分事件 | Asst Python API 不提供通用 OCR，get_image 仅截图。六星只跳过该槽。缺独立终态证据不等于已完成。 |
| 少前 2 | MaaGF2 v2.8.6 源码包含邮件、免费礼包、班组、调度室、活动层、扫荡、版本物资及领奖等节点 | 逐项启用已核验子图。不开整组任务里的药水、神秘箱、兑换、拆解和无关资源操作。版本活动名称、关卡和许可必须精确匹配。 |

查看固定版本和上游入口，均不启动游戏：

    python scripts/maa_source.py list --game arknights
    python scripts/maa_source.py list --game gf2
    python scripts/daily.py plan

最终少前 2 仍以 daily.py verify-gf2 独立核验所有必做项，不以活跃度替代免费礼包、班组、调度或活动。方舟战斗、基建、公招、信用与各类奖励也分别汇报。


## 明日方舟的实际入口

- 收到已授权的执行请求后，公招优先从已核四槽页使用 `ark_operations_v2.py --stage recruit --execute --page-probe <probe JSON>`，遇到首页误入设置按[导航复核](MUMU-DAILY.md#主题首页误入界面配置时)处理。信用可用 `ark_operations_v2.py --stage mall --execute --native-home`。
- 首次领奖先进入日常任务页，目视核对页签、无弹窗和正确账号，用新鲜完整探针执行 `ark_operations_v2.py --stage final-awards --execute --page-probe <probe JSON>`。主题首页的设置图标可能误导原生导航。已有未知提交保留原回执，独立查看日常、周常及邮箱的实际结果，不重跑整段。
- **基建从总览进入。** 部分主题下 MAA 把主页入口匹配成界面设置，`Infrast-Entry` 随后失败、贸易站尚未运行。先在专用 MuMu ADB 中打开基建主地图，画面必须可见「进驻总览」入口与「建造模式 OFF」，不点进入进驻名单或建造模式。运行 `python scripts/mumu_guest.py probe --game arknights`，目视复核这张截图后，60 秒内执行 `python scripts/ark_operations_v2.py --stage infrast --execute --infrast-overview-probe <probe JSON>`（选返回的 `probe` 路径，不是 PNG）。脚本重新对同一设备、前台进程和总览控件取证，交给原生 MAA 做后续识别和执行；不使用首页模板启动本阶段。历史失败或未知账本保留，不重跑。
- 新基建原生任务同时禁用线索交流和自动赠送分支。固定版 MaaCore 在满仓且启用交流时，可能不顾关闭自动赠送而快速传递重复线索。会客室另行在明确不送不丢的路径核对；缺线索报告实际缺项。
- 基建实机取证的图像解码使用 Pillow；预览、历史回执和其余无图像依赖的 MAA 入口不需要安装它。
- `ark_operations_v2.py --stage <阶段> --native-report` 不连接游戏。它从已封存的 MaaCore 回执提取确认招募、标签刷新、保护标签、设施访问、交付、无人机、信用和邮件模板等正向证据，不再逐帧重读这些回调已说明的动作。回调次数不是消费数或实际库存。
- 公招最终四槽、基建最终剩余待办和无人机、信用金额/商品实际变动，以及日/周奖励页终态不由这些回调完整暴露。无人机只用于 Money 贸易站，实机验收需同时核对余额扣减及同一龙门币订单倒计时推进或转入完成；零次确认回调不等于实测失败或成功，有确认回调也不等于实际消耗。奖励三页最终验收不被替换为单个回调。


### 基建收尾和当天新产出

首次仍用 `--stage infrast`，执行 Normal 换班、收菜和龙门币贸易站加速。先读 `base_review` 或只读运行 `python scripts/ark_operations_v2.py --stage infrast --native-report`。

- `harvest_callbacks` 按制造产物、订单、信赖、材料列出原生点击回调。零次表示没看到该类回调，多次可能是同一按钮。另查剩余待办，线索、疲劳和生产中订单分开记。
- `facility_errors` 列出有错误回调的设施。核对换班、疲劳和宿舍。无人机看余额扣减及同一龙门币订单推进或完成。加速确认、交付和停止模板都不能单独证明实际消耗。

完整基建已正常结束，当天又有明确可收产出或可用无人机时，按需选择下列单项。两者都不重新排班，也不自动增加定时任务。

| 离线预览 | 当次授权后应先核实的现场 | 原生动作 |
| --- | --- | --- |
| `python scripts/ark_operations_v2.py --stage infrast-collect` | 基建主地图、建造模式 OFF、待办铃铛，已确认有可领产出 | 打开通知并按原版识别连续收取，含交订单、信赖和材料 |
| `python scripts/ark_operations_v2.py --stage infrast-drones` | 贸易站订单详情，龙门商法、无人机协助、可用余额和当前订单均可见 | 原版贸易加速，按订单连续使用并交付，可能耗尽可用无人机 |

每项都要在同一共享运行目录使用新鲜的 MuMu 1920×1080 探针。核对账号、目标和弹窗后，在对应命令加 `--execute --page-probe <本页探针 JSON>`。脚本核对原回执、固定资源、设备和两次页面识别。每游戏日每项仅一次，补收与原 `--collect-ready` 互斥。已有失败、未决或不明提交时保留现场，禁止重放。用对应阶段的 `--native-report` 查回调，复核前后画面再报告结果。缺证据写未确认。

## 少前 2 的实际入口

- `workflow.py plan --game gf2` 单独列出 `native_alternatives`。它们替代同一阶段的手动输入，不是再执行一遍。
- 执行示例：`workflow.py step --game gf2 --step native-dispatch --mode execute`。其他已隔离阶段为 `native-mail`、`native-dispatch-production`、`native-daily-rewards`、`native-watering`。运行时需处于对应页面，由固定范围 MaaFramework OCR 正向识别后才点击，不接收人工坐标。本轮未做账号端自动导航的承诺。
- 调度奖和重派、邮件、领奖、生产与浇水各有原生证据；看不到结果就保留该阶段未决，不把全部日常记完。领取操作与每日四档的独立验收不合并。
- 茶、烹调、免费商店、班组和当前活动仍用只读原生识别辅助定位和现场核验。原生「喝茶」点星标饮品，不能默认用于指定的免费茶；栽培全流程可能播种，因此只执行独立浇水节点。现固定来源没有当前活动的精确 KF-1-5 适配，不以其他五级识别替代。
