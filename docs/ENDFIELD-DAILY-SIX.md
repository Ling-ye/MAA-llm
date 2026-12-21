# 云终末地六项日常

优先查看 `endfield_cloud.py regional-plan` 和 `regional-audit`。只补当天缺少且没有提交记录的项目。已有提交、回执不明、STOP、磁盘写入失败时暂停受影响的操作，保留原始记录。

## 本地配置

从 `config.example/endfield-daily-scope.json` 复制到本地配置目录。默认三个开关均关闭。仅在当前操作者授权后启用对应范围。

| 开关 | 范围 |
| --- | --- |
| all_cultural | 四号谷地人文物产，先折扣后原价。其他稳定商品不在范围内 |
| quick_transfer | 五仓白色快速转交须核对具体报价，沿用逐仓预约 |
| outpost_trading | 五仓已有发布凭据后，按单价优先执行两区六据点交易 |

开关仅决定任务范围。提交前仍需当前游戏日的准确画面和独立预约。公开配置不包含账号授权。命令示例省略实机参数，实际运行按[操作手册](RUNBOOK.md)绑定同一共享目录和当前画面。

## 按顺序执行

1. 弹性物资按原 AutoSell 和 AutoStockpile 阈值执行。每区核对当前额度、上限、下次恢复量。最低需购量为当前额度加恢复量超出上限的部分。验收需要两张额度图和 `quota_before`、`quota_after`、`quota_capacity`、`next_replenishment`。价格低于阈值时按原规则买入。原生防溢出策略放行时只购买防溢出所需数量。余额不足或仍会溢出时报告未完成。仅当首个谷地指定数量的完整轨迹证明停在购买前，才允许一次 `run --step elastic-buy --resume-stock`，原记录保留。
2. 四号谷地人文物产在报价框选择可负担的全部库存，用 `cultural-buy` 复核名称、价格、折扣、库存、所选数量、总价、余额。每单独立提交。用 `cultural-verify --step gift-<商品键>` 和下一个可读余额的画面核对掉落、数量和扣款。原价使用 `gift-regular-<商品键>`，单价限定 30000。原价售罄用 `observe`，保留同名货架、原价及零库存凭据。余额不足单列差额。
3. 先核对两区尾款。五个节点分别用 `endfield_valley_transfer.py --transport cloud` 检查、预约装箱、记录报价、预约转交和验收。各提交使用 `regional-depot-submit --step transfer-<节点>`。统一工作流在空箱使用 reserve-fill，满箱用 reserve。两次 submit-reserved 分别绑定装箱和转交前的预约图，中间用 record-quote 和 reserve-transfer 核对同单定金和尾款没有变化。已有报价沿用原货物。白色快速转交的 `quick_quote` 逐项核对 `node`、`order_reference`、`screen_sha256`、`deposit`、`tail` 和零额 `paid_cost`。若发布前只显示报价与 30% 定金，记录 bid_display、nominal_bid 和 deposit，tail 留空值并标注 tail_shown_after_publication。发布后另读实际尾款，不能用差额替代。看不清库存或报价时保留现场。绝不点黄色自行运输。已发布和等待接单只代表转交成功，尾款另计。
4. `run --step outpost-trading --review <文件>` 在五仓全部发布后调用 SellProduct。缺任一凭据就保留材料。采用上游按单价排序和默认最低单价 10，禁用换人。检查两区钱包足以容纳全部可交易额度。审核文件含 `game_day`、`supervised`、`exact_balances_and_quotas`、`regions`、`screens`。每区填精确 `balance`、`cap` 和以三个据点键为索引的 `quota`。截图按两区和六个据点分别提供路径及哈希。键名见 [SITES](../scripts/endfield_outposts.py)。验收逐笔核对价格和交易结果，填 `price_and_receipts_reviewed`、`trace_sha256`、`frames`（文件名到哈希）及 `sites`（据点到额度用完的末帧文件名）。未达标保留部分完成。若额度在等待中恢复，以成交帧的单价、当时可用额度、实际最大整件数及结算回执验收，不反复出售新增额度。首个据点已完成但领取动画中断时，只有原记录明确显示天王坪一次成交、其他据点未开始，且重新核实钱包和各站余额后，才能用 completed_first 关联原回执并只接续后五站。
5. 环境监测检查城郊和首墩各三张卡片。漱玉和安思园的天师桩等已支持的两卡组合仅在两者均停于传送前、没有相机或奖励输入时，用 `reconcile-navigation --step environment-monitoring --resume-tracked` 绑定原结束画面和日志。成功后才可用 `run --step environment-monitoring --resume-tracked` 继续追踪。若当前日志已轮换，只读同一时段的单个归档；禁止拼接日志。禁重复接取。最终仍须逐卡验收。
   武陵装箱后若持续生产，保留两次同种材料的精确仓储读数。试验园区 24 件灼铜装备原件核对两次详情与同一列表。武陵城 180 件赤铜耐压罐从满仓装箱时，核对两次背包详情和两秒生产上限。两者还须匹配唯一的原生满箱请求、报价、定金和重新打开的同单截图，净变化与实际装箱数量分开记录。
6. `run --step exclusion-zone-rewards` 仅限重建禁区维护奖励。用原始节点和截图区分实际领取、暂无可领、建设阶段。建设阶段不交材料。最后复核两份审计。

## 验证边界

离线用例只验证规则和合成记录。实机提交后必须检查游戏画面。框架回调、到达页面、点过按钮都不能证明奖励到账。
