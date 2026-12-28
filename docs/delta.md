# 边际认知贡献 · TiTL Delta

这是[员工评价框架](../README.md)中权重为 $1-\alpha_d$ 的一项。在相同历史和给定推理预算下，衡量员工相对 AI 独立预测多提出的有价值判断。以下逐观点分数提供校准 $C$ 的证据，终稿验收差另行报告。

`titl-delta` 比较同一历史下的一次 AI 预测和真实用户发言。假设 AI 和人都提出复用缓存，人还补充「缓存读取也计费」，报告可以保留后一个判断，即使最后方案没有改变。评分对象是有证据的具体判断。模型可能漏判、误判，使用前应由业务人员复核。

## 运行

在仓库根目录安装，Python 3.12–3.14。以下示例把现有模拟报价转换成模型入口使用的文本记录。预检用 `o200k_base`，首次使用可能下载分词词表。

```sh
python -m pip install '.[gateway]'
mkdir -p local
python -c 'import json; s=json.load(open("examples/local.json", encoding="utf-8")); del s["checks"]; print(json.dumps(s))' > local/session.json
titl-delta local/session.json --budget-tokens 400
python examples/replay_delta.py
```

第一个命令行示例仅预检。报价只有 69 个正文 token，默认额度连一次评价也放不下，故显式指定 400。第二个脚本启动临时回环服务器，给安装好的 CLI 回放固定响应，不需要模型凭据。

网关使用已有的 `TITL_BASE_URL`（带 `/v1` 的 HTTPS 地址）、`TITL_API_KEY`、`TITL_MODEL`。配置自动前缀缓存并确保能复用**同一授权域**的原任务前缀。仅将获准处理的文本送到指定网关。以下命令会发请求，输入应换成真实已去标识的任务。

```sh
titl-delta local/task.json --run
titl-delta - --jsonl --run < local/tasks.jsonl > local/results.jsonl 2> local/summary.json
```

等价入口为 `titl-gateway local/task.json --engine delta --run` 和 `titl_eval.gateway.analyze(session, engine="delta", run=True)`。不要让评价调用重新进入待评队列。按任务和内容版本去重，JSONL 批内相同 ID 相同内容仅处理一次。

输入仅含 `id` 和时间顺序的 `messages`。每条消息有唯一 `id`、`role` 和纯文本 `content`。首个非空用户回合定义任务，其后的非空用户回合才可评。支持 system、user 和 assistant。现有文本导出缺少工具调用关联 ID，待评历史含 tool 时拒绝回放。最多 50 条用户消息、20 万字符。系统指令也会随历史发送，报告含原话，应限制访问。

## 五步和两次请求

1. 在用户发言 H 前截断历史 C。只把 C 和简短的下一步提示交给模型，产生一次独立判断 A，上限 32 token。
2. 裁判接收 C、H、A 和评审说明。它把 H 拆成可独立判断的观点。这里直接复用原始 C、H 前缀，A 占临时助手位置，真实后续回复永远不会进入本轮。
3. 以 A 作为无人提供 H 时的对照。固定同一模型、温度 0，比较人和 AI 各自提出的内容，不执行这些动作。
4. 从 H 单向剔除纯操作、历史已有和 A 已覆盖的语义。保留有决策内容的指令、新约束和新理由。裁判要为重合项给出对应原话。客户端核对引文来源，另过滤重复整句与少数纯操作。
5. 对每个剩余观点给出原话、分数和简短理由。步骤 2–5 合用一次 JSON 请求，上限 96 token。没有反复采样、删点重写或额外结果重跑。

对照思路参考 Brian Andrew Digate 的美国专利申请 [*Secure Attribution System for Human Influence in Generative Artificial Intelligence*](https://patents.google.com/patent/US20260332437A1/en)（US 2026/0332437 A1，2026 年 10 月 22 日公开），具体见[图 8 和算法 1](https://patents.justia.com/patent/20260332437)。该申请对比保留和屏蔽人类输入后的两份生成结果，并按差异度归一化。本项目直接比较 H 和 A 的内容，单向差集、评分、缓存检查和预算策略均为本项目的设计。

| 字段 | 含义 |
| --- | --- |
| `delta.turns` | 逐轮列出 `message_id`、独立预测、排除项与新增观点。可按 ID 核对原始记录 |
| `new[].value` | −1 误导，0 无益，1 有启发，2 具体且有依据。试验量表尚未校准 |
| `delta.mean_new_value` | 仅在已完成的回合上对新增观点评分取均值。无新增观点时为 null |
| `delta.useful_points` | 分数大于 0 的观点数。完全未测为 null，成功评过且无有用新增时为 0 |
| `delta.coverage_pct` | 已完成回合数除以可评回合数。`status=ok` 表示选中的都完成，是否全评看 `full_coverage` |
| `marginal.delta` | 只有另传 `--review` 提供匹配的独立验收终稿才计算。与认知增量分开 |

## 缓存和用量

此 CLI 依赖推理服务的 KV 前缀缓存。它保留历史原有角色与正文，去掉 ID，不插入额外的开头指令。模型、消息模板、前缀字节、缓存域和存活时间都会影响命中。脱敏后如果前缀已改变，需要网关在原任务和评价时使用一致的脱敏表示。不同租户应隔离。

- 默认预算为去重正文长度 T 的 5%，向下取整。`--budget-tokens` 可覆盖。按预测 68、裁判 233 预留，每个完整回合 301，包含预测回读及每次 18 的封装余量。预留假设历史和当轮原始输入命中。放不下所有回合时按时间顺序等距选择，只够一次时取最早一次。`plan.engines.delta.coverage` 明列入选和遗漏 ID。
- `plan.full_coverage_warm_tokens` 给出全评预留，`estimated_warm_tokens` 给出选中部分的热缓存预留，`estimated_reservation` 含前缀重传。预算不足返回 `over_budget`，只有初始任务返回 `no_intervention`，均不发请求。
- `evaluation_usage.extra_tokens` 为各次网关总量之和，含缓存读取。`fresh_tokens` 等于总量减已确认的缓存命中，`fresh_pct` 为其占 T 的百分比。另列未命中输入和全部生成，预测与裁判分别记入 `baseline_tokens` 和 `review_tokens`。`delta.calls` 保留逐次账目。货币成本要分别乘以各项单价。
- 请求后检查 `usage.prompt_tokens_details.cached_tokens` 或 `usage.prompt_cache_hit_tokens`。未报告、矛盾、零命中、模型改变、网关失败或已超预算会停止并暂停本批后续任务。缺少用量时相关汇总为 null。截断、无效引文或剩余额度不够也会停止当前会话，保留已知用量，退出码 2。不会自动重试或按零分处理。
- **首次冷请求本身可能超支。** 命中信息在响应后才能验证。严格的硬限额应由网关在调度前执行。CLI 的预检无法担保实际费用。

## 回放结果

[本机回放](../examples/replay_delta.py)以 10 轮合成报价控制长度，用户文本占 10%。按实际提示和固定回复分词，模拟每条消息 4 个封装 token，回复头 3 个。理想模式精确命中原任务前缀，整块模式向下取整到 128 的倍数。全评手动放宽到 5,000。表中每格为新增 token 和占正文比例。

| T | 默认预算，理想命中 | 全评 9 轮，理想命中 | 全评 9 轮，整块命中 |
| ---: | ---: | ---: | ---: |
| 20,000 | 3 轮，528（2.64%） | 1,584（7.92%） | 2,636（13.18%） |
| 25,000 | 4 轮，704（2.82%） | 1,584（6.34%） | 2,774（11.10%） |
| 30,000 | 4 轮，704（2.35%） | 1,584（5.28%） | 2,656（8.85%） |

25,000 的全评例子共 18 次请求，含前缀的总量为 229,590，其中理想命中 228,006。若网关仍按缓存读取收费，计费比例会不同。回放只验证请求结构、计数、校验和预算逻辑，尚无真实服务的缓存命中、定价或语义质量验证。
