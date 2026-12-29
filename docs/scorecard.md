# 一页协作评估报告

每份报告覆盖一人在同一职能、同一周期内的一批任务。先固定模型版本、评价预算和部门权重。报告用于复核样本和设计试点。分数还没有用独立工作质量数据校准。

## 使用方式

在仓库根目录安装。输出默认是 `reports/` 下带时间戳的 HTML，支持手机阅读及 A4 打印。用 `-o` 指定新路径，已有文件不会被覆盖。

```sh
python -m pip install .
titl-report examples/scorecard.json --retrospective
titl-report examples/fluency.json --profile research
```

导出 PDF 时安装可选依赖和 Chromium，并确保系统有中文字体，例如 Noto Sans CJK SC。程序会校验 PDF 恰好一页。以下命令只使用[模拟标注](../examples/scorecard.json)。

```sh
python -m pip install '.[pdf]'
playwright install chromium
titl-report examples/scorecard.json --retrospective -o reports/demo.pdf
```

### 公司后台

输入与 [AI Fluency 的网关格式](fluency.md) 相同。用 `.json` 提交单一会话，或用 `.jsonl` 逐行提交。原始 Claude Code 事件文件需要先转换成网关会话。每批必须只有一人，ID 唯一，按时间排列。程序不根据文本猜测员工身份。先在上游去重、去标识并固定版本。

| 运行方式 | 需要的数据 | 本次模型请求 |
| --- | --- | --- |
| 默认 | 网关任务与可用的工具事件 | 无，只有 F 及已有行为明细 |
| `--delta FILE` | 上述任务及同批 `titl-delta` 逐会话 JSON 或 JSONL，不能用汇总值代替 | 无，复用既有对照 |
| `--run` | 上述任务及[指定网关与前缀缓存](delta.md) | 每个入选回合最多一次预测和一次判断 |
| `--retrospective` | 明确标注的历史片段 | 无，报告标识为非盲回顾试算 |

例如后台已留存本批 `titl-delta` 输出，可以直接生成 PDF。标准输出是可供归档的 JSON，包含各指标的分母、未知数、覆盖率、达标情况、两项分数、加权贡献、总分、评估轮数和本次用量。

```sh
titl-report local/tasks.jsonl --delta local/delta.jsonl --profile research \
  --label '研发试点 A' --period '第 1 周' -o reports/week1.pdf
```

复用路径核对任务 ID、首轮、入选和省略的发言 ID、状态、引文及分值。旧结果没有完整原文的版本指纹，须由上游确保同一 ID 对应同一版输入。同批次缺失、冲突或不完整的回执会被拒绝。

首次在线评价需显式使用 `--run`。网关参数为 `TITL_BASE_URL`、`TITL_API_KEY` 和 `TITL_MODEL`。只处理获准发送的对话。该命令只将 `id` 与 `messages` 传给 Delta，工具事件和验收快照留在本地。

```sh
python -m pip install '.[gateway,pdf]'
titl-report local/tasks.jsonl --profile research --run -o reports/pilot.pdf
```

沿用 [Delta 的抽样和停止规则](delta.md)。默认按单任务正文的 5% 预留扣除缓存读取后的 token，可用 `--budget-tokens` 指定绝对预算。缓存失效、网关中断等异常下不合成 C 或 S，生成提示页并返回状态码 2。若只因预算不足未选中任何轮次，正常输出缺失值。

### 评价额外消耗了多少 token

按发起评价请求的任务汇总，分母 $T$ 为这些任务的原始对话正文 token 之和，每个任务只计一次，使用 `o200k_base` 分词。未发起请求的任务不进入分母。$E$ 为全部预测和判分请求的输入与输出 token 总量，$H$ 为网关确认的缓存命中输入。即使请求未成功评分，已有的用量也计入开销。

| 报告项 | JSON 字段 | 计算方法 |
| --- | --- | --- |
| 含缓存读取 | `evaluation_usage.overhead_pct` | $100 E/T$ |
| 扣除缓存读取 | `evaluation_usage.fresh_pct` | $100 (E-H)/T$ |

两项均为百分数，先合计再相除。例如原文共 10,000 token，评价调用 3,000，其中缓存命中 2,800，报告显示 30% 和 2%。缓存读取可能收费，具体金额以服务方账单为准。F 的本地规则和排版不调用模型。

复用时 `calls`、`total_tokens`、`fresh_tokens` 只记录本次命令。嵌套的 `evaluation_usage` 与页面保留原评分回执。没有可用分母或任一已请求任务缺少用量时，两项留空。只有缓存信息不完整时，仍显示含缓存读取的比例。须结合已评轮次看覆盖情况。

回顾标注可以提供正整数 `estimated_original_tokens` 及说明 `estimate_basis`。安装 `.[count]` 后即可按当前预测和判分上限推算理想前缀命中时的预留比例，首次分词可能下载公开词表。仅在 `projection` 下返回预算情景，不填写实测字段。按已标注回合数预留，包含已评但无新增的回合。按整批计算的 5% 临界点不保证每个会话都能容纳对应轮次。此估算不含历史标注、缓存读取、人工复核、重试和其他服务开销。

## 试行计分规则

1. **F 反映协作行为。** 从 [AI Fluency](fluency.md) 的八项习惯中，取至少有 20 次可判定机会且覆盖率达 80% 的项目。覆盖率等于可判定次数除以可判定与未知次数之和。单项分为命中率乘 100。至少两项达标才对达标项等权平均。保留其余分项和分母，未知不记为失败。上游五级量表独立保留。中文识别尤其需要抽查。
2. **C 反映新增判断。** 在每个已评回合中对新增判断的 −1、0、1、2 评分取均值。已评且全被排除的一轮记 0，未评轮不计入。对各轮等权平均，乘 50 并截到 0 至 100。负值可以抵消其他判断，增加拆分条数不会增加该轮的权重。报告中的分布按条统计，合成按轮统计。
3. **按[职能](../README.md)加权。** 用原始精度计算 `S = αF + (1−α)C`，页面显示一位小数。任一项缺失则 S 留空。例如模拟样本的 F 为 100，C 为 50，软件工程权重为 38% 和 62%，总分 69。只改变一条正分判断，将它下调一级，报告列出可能的最大降幅。此结果是敏感性分析，不能解释为置信区间。

## 只有历史摘录时

参考 [scorecard.json](../examples/scorecard.json)。每条记录有唯一的 `id` 和说明 `note`。行为 `f` 使用上游的八个键名，见报告 JSON 的 `metrics`。命中、未命中、未知分别写 `true`、`false`、`null`，不适用则省略。新增观点 `c` 为带 `label` 和 `value` 的列表。空列表代表已判无新增，未评则省略。可在文件中指定 `profile`、`label`、`period`，命令行优先。

回顾模式用于试算，允许对至少两个有可判定记录的行为合成 F，同时报告真正达标的项数。不得把摘录当成完整日志，也不能用回顾分数与网关分数混排。对照摘要 `prediction`、行为实例 `example_f`、证据限制 `comparison` 和最多三条判断标签会显示在报告中，请先脱敏。默认取前三条，也可用观点的 `highlight: true` 选择展示项，不影响得分。说明 `note` 不会输出。正常网关报告不打印原话、命令、会话 ID 或模型输出。原始输入、回执和个人报告分别保存在本地受控位置，仓库只存放模拟示例。
