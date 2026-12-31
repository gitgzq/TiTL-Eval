# 公司网关接入指南

通过公司接口按读取人、员工、渠道和时间段获取数据，见[多渠道读取与授权](channels.md)。该入口可分别返回汇总和证据摘录。下述本地命令假设调用者已经获准读取输入文件。

如需直接输出一份报告，用 [`titl-report`](scorecard.md) 读取同一人的整批任务和工具事件。一次命令可计算两个维度、按职能加权并写入 HTML 或单页 PDF。已有同批 Delta 评分可离线复用。

[员工评价框架](../README.md)中的两个维度各用一个入口。先按评价对象和周期划分数据，再按用途导出。

| 维度 | 网关入口 | 输入 | 读取结果 |
| --- | --- | --- | --- |
| [AI 使用能力](fluency.md) | `--engine ai-fluency` | 同一人的任务和工具事件，每行一个任务。原始 Claude Code 日志请用 `titl-fluency --claude-code` | 批次汇总的 `ai_fluency.habits`、`level_status` 与 `level` |
| [边际认知贡献](delta.md) | `--engine delta` | 只有 `id` 和 `messages` 的可回放会话。缺少关联 ID 的工具消息无法回放 | 逐任务的 `delta.turns`、`mean_new_value` 与 `coverage_pct` |

同一项任务的两份导出要保留相同的任务 ID。以下示例使用本地模拟任务。只做预检时，认知贡献入口仅输出计划。正式运行前请阅读[缓存和预算约束](delta.md)。

```sh
python -m pip install '.[gateway]'
titl-gateway examples/fluency.json --engine ai-fluency
mkdir -p local
python -c 'import json; s=json.load(open("examples/fluency.json", encoding="utf-8")); del s["tool_events"]; print(json.dumps(s))' > local/fluency-text.json
titl-gateway local/fluency-text.json --engine delta --budget-tokens 400
```

批量运行时，先查状态、覆盖率和缺失值，再交由业务人员复核。不要把单项未知填成零，也不要对等级直接取均值。下文保留默认本地分析、历史对照引擎及其成本实验，便于复核和迁移。参数 `--engine both` 专指 HVA 与 CodeFluent 的组合。

## 默认本地分析与独立验收

用 Python 3.12–3.14 安装。任务结束后按业务 ID 去重、去标识，按时间顺序导出会话。每行一个完整 JSON 对象，别把每次请求中重复的历史再次拼入。员工端无需安装扩展。

```sh
python -m pip install .
titl-gateway examples/local.json
titl-gateway examples/local.json --review examples/quote.json
# 模拟网关输入。实际部署时将批量导出流接到标准输入
mkdir -p local
python -c 'import json; print(json.dumps(json.load(open("examples/local.json", encoding="utf-8"))))' > local/tasks.jsonl
titl-gateway - --jsonl --budget-tokens 0 < local/tasks.jsonl > local/results.jsonl 2> local/summary.json
```

也可以在后台进程调用 `titl_eval.gateway.analyze(session)`。基础包安装后不需要网络、权重、分词词表或 API 密钥。即使传 `--run`，默认的 `local` 也只走本地。结果不回显正文与工具命令。请使用不含姓名、原话或机密的 ID。示例输入与验收均为模拟数据。

### 如何读各项结果

| 问题 | 最少输入 | 输出与边界 |
| --- | --- | --- |
| 工作中有哪些驾驭 AI 的行为 | 用户消息 | `local.behavior_message_ids` 列出 11 类行为的候选证据，`null` 表示未观察到。只读用户发言，类别数只能描述证据覆盖 |
| 跨任务协作习惯 | 同一人的会话与工具轨迹 | 显式选 `--engine ai-fluency` 时增加 `ai_fluency.habits` 和达标后的 `level`，不混入人工复核的四级分或业务权重 |
| 介入后有没有改好 | 同一验收套件的前后两份 `checks` | `local.observed_change` 记录修复、退化和通过率变化。可能还包含模型继续工作带来的改善 |
| 人机比 AI 单独终稿好多少 | `--review` 中匹配的独立验收对 | `marginal.delta` 为人机分减纯 AI 分，范围 −1 至 1。缺少对照时为 `null`，不自动补跑模型 |

[报价示例](../examples/local.json)的两项检查从 1 项通过增加到 2 项，前后提高 50 个百分点。只给会话时，独立差值未知。另传[独立验收](../examples/quote.json)后，Q01 按整单合格标准从 0 提高到 1。批量本地模式允许只给少数任务配对。单条模式显式提供不匹配的验收文件会报错。

### 本地方法和实现出处

- [AI Fluency 固定版本](https://github.com/Feloguarin/ai-fluency/blob/f9cf06eb278db763fa4065bb38c661ba624c0674/insight.py)提供[提示词识别](../titl_eval/ai_fluency_core.py)和 [v2.1.0 事件、习惯及等级算法](../titl_eval/_fluency_v2.py)。默认 `local` 只复用前者。`titl-fluency` 启用后者，保留上游语言规则，网关的中文线索在 `local` 单列。
- [CodeFluent 固定版本](https://github.com/frederick-douglas-pearce/codefluent/blob/3bf1bba6ceb730361d0c0dd1bbdf454edfeaba67/webapp/verification_behaviors.py)提供[工具序列统计代码](../titl_eval/codefluent_verify.py)。相邻编辑合为一组，向后看 10 个工具事件内是否有 Read 或 Grep。向前查提交前 10 个事件内是否运行测试，在前一次提交处停止。只反映工具轨迹，无法据此判断谁主动要求复核、测试是否通过。
- 上述模块各保留 MIT 许可。本项目在 [local.py](../titl_eval/local.py) 增加中文与英文线索、行为映射、前后验收比较和消息定位。行为名沿用 CodeFluent，规则结果不等价于它的模型评分。助手首条回复有明确承认错误的措辞时记录消息对，单列在 `assistant_acknowledgments`，不加分。
- 规则过滤引用行、代码围栏及部分粘贴文本，取每条用户消息开头最多 600 字符，尽量保留末尾独立短问句。缩短的消息列在 `shortened_ids`。长上下文、隐含推理、转述和无明确关键词的纠偏容易漏检，引用别人的指令也可能误命中。请用原始记录复核，勿按命中多少给员工评级。

### 输入与成本核算

- 必填 `id` 和 `messages`，每条消息含唯一 `id`、`role` 和纯文本 `content`。支持 `user`、`assistant`、`tool`、`system`。每份最多 50 条用户消息和 20 万字符。超限显式报错。
- 仅本地模式接受可选的 `tool_events` 和 `checks`。前者是按调用顺序记录的数组，例如 `[{"name":"Edit"},{"name":"Read"},{"name":"Bash","command":"pytest"},{"name":"Bash","command":"git commit"}]`。只匹配文本，不执行命令。没有编辑或提交时，对应比率为 `null`。后者格式见[示例](../examples/local.json)，两份检查须对应按时间排序的两条助手消息，中间有人介入，且验收套件版本和布尔检查项 ID 集合一致。数据由可信的 CI 或业务验收系统提供。
- `evaluation_usage` 只统计当前进程新增推理。本地不加载分词器，`original_tokens` 留空。对非空会话，额外用量为 0，比例为 0%。批次没有处理任何会话时比例留空。批处理汇总分别列出处理、行为命中、前后验收和独立配对任务数。去重范围为单进程，跨进程请在上游按任务和版本去重。
- **全链路预算**按评价新增的对照、证据提取、复核与其他调用之和除以原始任务 token 数核算。若另开模型补对照或抽查，必须另记成本，见[用量定义](guide.md)。批处理的 `imported_review_usage` 原样单列验收文件的汇总用量，可能涉及其他任务，避免重复相加。CPU、存储与人工工时独立核算。`compact` 默认按正文的 5% 预检总量，`delta` 默认按 5% 预检扣除缓存命中后的新增量。

### 旧版本地规则复测

- 同一批 8 份中文会话摘录包含 24 条用户消息和 15 条助手摘录，共 2,143 个正文 token。禁用网络和子进程后 8 份均完成，模型请求 0 次。开发环境预热后 51 次整批处理 CPU 时间中位数约 8 毫秒，含 JSONL 解析和序列化。2 万、2.5 万、3 万 token 的合成任务也全部离线处理。时间取决于机器、文本和并发。
- 每个「会话 × 行为类别」只计一次。8 份摘录的 32 个先前参考标注中，规则找回 19 个，漏 13 个，另命中 1 个。中文样本用于调试，参考标注来自先前的助手分析，不能用来估算线上准确率。8 份均无独立 AI 对照，边际贡献留空。私有摘录不入库。
- 在 [CodeFluent 的 46 份标注会话](https://github.com/frederick-douglas-pearce/codefluent/blob/3bf1bba6ceb730361d0c0dd1bbdf454edfeaba67/shared/eval/golden_set.json)中只取用户发言，不使用标签、工具或元数据做预测。相符阳性 59，误报 30，漏报 116，精确率 66.3%，召回率 33.7%。这是规则对公开行为标注的匹配率。可下载该 JSON 后在本地运行 `python examples/compare_local.py golden_set.json` 复核。

## 可选对照方法 · HVA 与 CodeFluent

从 0.4 升级时，旧的双引擎评审入口须显式写 `--engine both`。模型入口只接受必填的会话字段，去掉本地工具和验收附加字段后再使用。

```sh
python -m pip install '.[gateway]'
mkdir -p local
python -c 'import json; s=json.load(open("examples/local.json", encoding="utf-8")); del s["checks"]; print(json.dumps(s))' > local/session.json
titl-gateway local/session.json --engine both --review examples/quote.json
titl-gateway local/session.json --engine both --budget-tokens 1250
```

以上只做预检。首次分词可能下载公开词表，隔离网络可在构建镜像时预热 `o200k_base` 并保留 `TIKTOKEN_CACHE_DIR`。网关应按凭据或路由过滤评价请求，避免循环评价。

- `--run` 才提交模型请求。由密钥管理系统注入 `TITL_BASE_URL`（含 API 前缀，如 `https://gateway.example/v1`）、`TITL_API_KEY` 和 `TITL_MODEL`。接口须兼容 Chat Completions 及 JSON 对象输出。远程地址须使用 HTTPS，本机回环可用 HTTP。原版模式每次请求至多生成 1,024 token，轻量模式上限为 224，均无自动重试。
- `--engine hva` 或 `--engine codefluent` 可单独运行。Python 入口为 `titl_eval.gateway.analyze(session, engine="both", run=True)`。只处理获准传入指定网关的记录。程序不自动脱敏，HVA 会发送历史中包括工具、系统在内的文本。报告含原话和模型解释，应限制访问与留存。
- 输出 JSON 包含 `plan`、`marginal`、所选引擎的结果和本次 `evaluation_usage`。预算预检、未入样和预算超限均不请求模型。格式错误保留未决项，传输失败停止后续请求。结果不完整返回退出码 2。用量缺失时总用量为 `null`，已知用量仍保留在各调用中。网关重投消息时请按任务、内容版本、模型和评分版本去重。

## 轻量模式和批量入口

`--engine compact` 是本项目新增的一次调用方案，沿用 HVA 的六类贡献和 CodeFluent 的十一项行为名称。它更改了取证范围、提示和返回格式。原版评分模板与校验逻辑仍可通过 `--engine both` 单独运行。

```sh
# 提交前预检，默认保留正文 token 数的 5% 作为单次评价预算
titl-gateway local/session.json --engine compact
# 上面的演示任务很短。指定绝对额度以演示生成评价计划
titl-gateway local/session.json --engine compact --budget-tokens 1000
# 从标准输入流式读取会话，每行一个完整 JSON 对象
python -c 'import json; print(json.dumps(json.load(open("local/session.json", encoding="utf-8"))))' > local/tasks.jsonl
titl-gateway - --jsonl --engine compact < local/tasks.jsonl > local/results.jsonl
```

以上命令不会请求评分模型。配置内部网关并获准处理这批任务后，给最后一条加 `--run`。也可直接把 JSONL 文件路径放在 `-` 的位置。Python 入口为 `analyze(session, engine="compact", run=True)`，可为同一任务传入 `review`。

### 预检和账单

将时间顺序去重后的可见消息正文总长记为 T，四种角色都计入，分词器为 `o200k_base`。本地计算取整后的 `T × 5%`，显式 `--budget-tokens` 则覆盖此值。每单最多请求一次。预留包括序列化后实际提示文本、224 个输出 token 和 64 个接口封装 token。预算连一组摘录也放不下时返回 `over_budget`，不自动切换到较贵引擎。短任务尤其常见，已有独立验收差仍然保留。

| 模拟正文 T | 请求输入 | 含输出及封装的预留 | 预留占 T | 可见用户原文比例 |
| ---: | ---: | ---: | ---: | ---: |
| 20,000 | 697 | 985 | 4.93% | 12.50% |
| 25,000 | 947 | 1,235 | 4.94% | 16.40% |
| 30,000 | 1,207 | 1,495 | 4.98% | 19.33% |

复用下文的 10 轮等长模拟任务，每轮都取到了片段。比例只表示发送的用户文本长度。实际分词、推理、封装、网关重试或抽查都会影响账单。单独运行原版抽查及重做纯 AI 对照的费用另外计入。请在网关设置实际硬限额。若上报总量高于此单预算，报告标记 `overrun`。缺失用量保持未知。

### 可以怎样使用摘录

1. 本地按用户轮次取样，优先覆盖更多轮，放不下时在全程等距选择。每轮取用户消息和下一次用户介入前最后一条非空助手消息。系统消息、工具正文、外部 ID 都不放进轻量提示。
2. 优先定位双方共同出现的连续片段。若没有匹配，在用户消息中寻找相对于周围重复内容更独特的 12 个 token 窗口。没有明显差别时截首尾。分片不拼成连续原话。具体规则见 [compact.py](../titl_eval/compact.py)。
3. 模型最多提取两条具体贡献。代码核验用户原话及可选的助手采纳原话都出自发出的同轮片段。十一项行为各指向一条用户消息，未见证据记为 `null`。可据此定位原文复核，不能把观察数折算成个人绩效或边际贡献。
4. 片段可能漏掉前文已有的想法、被忽略的纠错和没有重复原词的采纳。用 [test_gateway.py](../tests/test_gateway.py) 把同一个修正金额依次放到 10 个轮次的大段重复文本中间，助手照引和未照引两组各取到 10/10。该试验只检查金额是否进入提示。日常任务的召回率、模型判读准确率以及中文岗位适用性尚未测量。

### 批量任务的异常处理

每个非空输入行在标准输出得到一条结果。单次进程内同 ID 同内容标记 `duplicate`，同 ID 内容变化标记 `id_conflict`，均不再请求。跨进程去重由接入方负责。标准错误输出汇总 JSON，分别给出状态数、预留量、调用量和实际开销。分母取对应的计划或已请求任务正文之和，未入样和被跳过的任务不稀释比例。任一已请求任务用量不全时，批次总用量及实际占比为 `null`。遇到非法记录、ID 冲突、不完整结果、用量缺失或超支，批处理返回退出码 2。请只处理异常条目，避免整批重跑。

## 原始算法和接入范围

| 工具 | 上游如何评价 | 这里如何使用 |
| --- | --- | --- |
| [HVA 0.1.0a1](https://github.com/kling01/human-value-allocation/tree/c377c2b05b5443bfa6a1f302c2c0085951906e62) | [评分规则](https://github.com/kling01/human-value-allocation/blob/c377c2b05b5443bfa6a1f302c2c0085951906e62/src/human_value/evaluator.yaml)让模型逐轮对比此前历史、当轮用户消息和下次用户介入前的响应，识别目标、信息、约束、纠错、决策、检验。每轮 0 或 1 表示有无具体贡献，类别可并存 | 使用原模板、会话校验和[原话校验函数](../titl_eval/hva_core.py)。报告列出来源、后续反应及未决轮次。采纳也可能导致错误。只有 `--review` 提供同 ID 的合格对照时才给 `marginal.delta`，即人机验收分减纯 AI 验收分 |
| [CodeFluent](https://github.com/frederick-douglas-pearce/codefluent/tree/3bf1bba6ceb730361d0c0dd1bbdf454edfeaba67) | [v2.1 模板](../titl_eval/codefluent-v2.1.md)让模型判断 11 项协作行为、6 类编程互动模式之一和任务类型。[后端](https://github.com/frederick-douglas-pearce/codefluent/blob/3bf1bba6ceb730361d0c0dd1bbdf454edfeaba67/webapp/main.py)分别保留模型总分和按行为计算的有效分 | 使用原模板、[校验和聚合函数](../titl_eval/codefluent_core.py)。按默认上限取前 20 条用户提示，每条前 2,000 字符，报告省略量。无工作区加分，`effective_score = round(100 × 命中数 / 11)`。单列模型给的 `overall_score`。不足 3 条标低置信，缺失布尔值整次未决 |

两套上游均为 MIT 许可，授权全文分别随对应的核心模块保留。模板原样打包，评分核心抽取自固定提交。TiTL 自行实现会话拆分、成本预检、抽样和统一的网关请求。CodeFluent 原本面向 Claude Code，通用网关缺少的编辑器信号标成未知，提示文字做标签转义，不继承共享配置。不同模型、中文任务和非编程岗位都需要对照人工样本校准。行为覆盖率不自动折算为四级能力，单次观察不直接用于员工定级。

## HVA 和 CodeFluent 的 token 成本

构造 10 轮等长对话，用户占可见正文的 10%。逐次用 `o200k_base` 数实际构造的提示文本，包括模板及 HVA 各轮的历史前缀。最后一列给 11 次调用各留 1,024 个输出 token。[可复现用例](../tests/test_gateway.py)使用重复字符串控制长度，只测开销，不代表真实任务分布。

| 正文 T | HVA 输入 | CodeFluent 输入 | 合计输入 | 含输出预留 |
| ---: | ---: | ---: | ---: | ---: |
| 20,000 | 118,530 | 4,822 | 123,352 | 134,616 |
| 25,000 | 146,030 | 5,322 | 151,352 | 162,616 |
| 30,000 | 173,530 | 5,822 | 179,352 | 190,616 |

等长 n 轮时，HVA 重读正文约为 T × (n + 1) / 2，再加每次调用的模板和结构开销。以上预留量未计接口封装、模型分词差异、外部重试、重跑基线或人工复核。实际新增量取各次请求的网关用量，原文分母仍按本地分词。预检阈值不能代替网关硬限额。

**若想把批量抽查的平均开销控制在约 5% 以内**，可对同一任务流各执行一次以下命令。示例预检不会联系模型，完成授权和配置后各加 `--run`。抽样按网关分配的稳定任务 ID 确定，低比例样本为高比例样本的子集。

```sh
titl-gateway local/session.json --engine codefluent --sample-pct 10
titl-gateway local/session.json --engine hva --sample-pct 0.25
```

按 25,000 token 情景，平均每任务预留约 1,025 token（4.10%），由 6,346 × 10% 加 156,270 × 0.25% 得出。只有 10% 任务有行为评价，约 1/400 同时做逐轮分析。未入样任务不推分。这个试算假设任务 ID 分布均匀，实际比例和花费按批次复查。已有独立验收可在全量任务上直接算差值。

## 验证

```sh
python -m pip install '.[gateway]'
python examples/verify_quote.py
python -m unittest discover -s tests -v
```
