# TiTL Eval

**0.7 新增 [`titl-fluency`](docs/fluency.md)，离线统计 AI Fluency 的八项协作习惯，跨任务计算试验性等级。** [`titl-delta`](docs/delta.md) 继续衡量给定预算下，人比 AI 独立预测的下一步多提出了哪些有用判断。两项结果分开报告，原有 `titl-gateway` 默认行为不变。

## 快速试用 AI Fluency

在 Python 3.12–3.14 环境中安装基础包，无需密钥。以下两种网关命令等价。

```sh
python -m pip install .
titl-fluency examples/fluency.json
titl-gateway examples/fluency.json --engine ai-fluency
```

也可直接读指定的 Claude Code 会话文件或单个项目目录。把示例路径换成实际路径。

```sh
titl-fluency --claude-code "$HOME/.claude/projects/PROJECT_DIR"
```

[模拟任务](examples/fluency.json)里，开场要求、明确纠错、最后修改后检查、发布前检查均命中一次。单条任务的 `ai_fluency.level` 留空。**同一个人的多任务汇总**见[网关 JSONL 接法、评分门槛和局限](docs/fluency.md)。不把测试失败等同于没运行测试，也不能由测试日志推断是谁要求核验。

AI Fluency 在本机读已有记录，**新增 0 个模型 token**。这一成本只覆盖此引擎。下文的 5% 预算涉及其他模型调用。

## 快速试用认知增量 CLI

```sh
python -m pip install '.[gateway]'
python examples/replay_delta.py
```

以上命令在本机用合成会话和固定响应测试已安装的 CLI。接到有前缀缓存的模型网关后，`titl-delta local/session.json` 可预检，追加 `--run` 才发请求。也可以使用 `titl-gateway local/session.json --engine delta`。详见[输入示例、五步算法和缓存要求](docs/delta.md)。

**回放中全量评价超过 5%。** 在 25,000 token、10 轮的样例里，首轮定义任务，其余 9 轮全评，理想前缀命中时新增 1,584 token（6.34%）。默认按 5% 预留，实际覆盖 4/9 轮，新增 704（2.82%）。比例只含未命中部分和生成等新增量。缓存读取仍有开销，报告另列总量。这些数字来自模拟网关，尚未验证在线账单或语义准确率。

## 接到公司的 token 网关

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

[报价示例](examples/local.json)的两项检查从 1 项通过增加到 2 项，前后提高 50 个百分点。只给会话时，独立差值未知。另传[独立验收](examples/quote.json)后，Q01 按整单合格标准从 0 提高到 1。批量本地模式允许只给少数任务配对。单条模式显式提供不匹配的验收文件会报错。

### 本地方法和实现出处

- [AI Fluency 固定版本](https://github.com/Feloguarin/ai-fluency/blob/f9cf06eb278db763fa4065bb38c661ba624c0674/insight.py)提供[提示词识别](titl_eval/ai_fluency_core.py)和 [v2.1.0 事件、习惯及等级算法](titl_eval/_fluency_v2.py)。默认 `local` 只复用前者。`titl-fluency` 启用后者，保留上游语言规则，网关的中文线索在 `local` 单列。
- [CodeFluent 固定版本](https://github.com/frederick-douglas-pearce/codefluent/blob/3bf1bba6ceb730361d0c0dd1bbdf454edfeaba67/webapp/verification_behaviors.py)提供[工具序列统计代码](titl_eval/codefluent_verify.py)。相邻编辑合为一组，向后看 10 个工具事件内是否有 Read 或 Grep。向前查提交前 10 个事件内是否运行测试，在前一次提交处停止。只反映工具轨迹，无法据此判断谁主动要求复核、测试是否通过。
- 上述模块各保留 MIT 许可。本项目在 [local.py](titl_eval/local.py) 增加中文与英文线索、行为映射、前后验收比较和消息定位。行为名沿用 CodeFluent，规则结果不等价于它的模型评分。助手首条回复有明确承认错误的措辞时记录消息对，单列在 `assistant_acknowledgments`，不加分。
- 规则过滤引用行、代码围栏及部分粘贴文本，取每条用户消息开头最多 600 字符，尽量保留末尾独立短问句。缩短的消息列在 `shortened_ids`。长上下文、隐含推理、转述和无明确关键词的纠偏容易漏检，引用别人的指令也可能误命中。请用原始记录复核，勿按命中多少给员工评级。

### 输入与成本核算

- 必填 `id` 和 `messages`，每条消息含唯一 `id`、`role` 和纯文本 `content`。支持 `user`、`assistant`、`tool`、`system`。每份最多 50 条用户消息和 20 万字符。超限显式报错。
- 仅本地模式接受可选的 `tool_events` 和 `checks`。前者是按调用顺序记录的数组，例如 `[{"name":"Edit"},{"name":"Read"},{"name":"Bash","command":"pytest"},{"name":"Bash","command":"git commit"}]`。只匹配文本，不执行命令。没有编辑或提交时，对应比率为 `null`。后者格式见[示例](examples/local.json)，两份检查须对应按时间排序的两条助手消息，中间有人介入，且验收套件版本和布尔检查项 ID 集合一致。数据由可信的 CI 或业务验收系统提供。
- `evaluation_usage` 只统计当前进程新增推理。本地不加载分词器，`original_tokens` 留空。对非空会话，额外用量为 0，比例为 0%。批次没有处理任何会话时比例留空。批处理汇总分别列出处理、行为命中、前后验收和独立配对任务数。去重范围为单进程，跨进程请在上游按任务和版本去重。
- **全链路预算**按评价新增的对照、证据提取、复核与其他调用之和除以原始任务 token 数核算。若另开模型补对照或抽查，必须另记成本，见[用量定义](docs/guide.md)。批处理的 `imported_review_usage` 原样单列验收文件的汇总用量，可能涉及其他任务，避免重复相加。CPU、存储与人工工时独立核算。`compact` 默认按正文的 5% 预检总量，`delta` 默认按 5% 预检扣除缓存命中后的新增量。

### 离线复测

- 同一批 8 份中文会话摘录包含 24 条用户消息和 15 条助手摘录，共 2,143 个正文 token。禁用网络和子进程后 8 份均完成，模型请求 0 次。开发环境预热后 51 次整批处理 CPU 时间中位数约 8 毫秒，含 JSONL 解析和序列化。2 万、2.5 万、3 万 token 的合成任务也全部离线处理。时间取决于机器、文本和并发。
- 每个「会话 × 行为类别」只计一次。8 份摘录的 32 个先前参考标注中，规则找回 19 个，漏 13 个，另命中 1 个。中文样本用于调试，参考标注来自先前的助手分析，不能用来估算线上准确率。8 份均无独立 AI 对照，边际贡献留空。私有摘录不入库。
- 在 [CodeFluent 的 46 份标注会话](https://github.com/frederick-douglas-pearce/codefluent/blob/3bf1bba6ceb730361d0c0dd1bbdf454edfeaba67/shared/eval/golden_set.json)中只取用户发言，不使用标签、工具或元数据做预测。相符阳性 59，误报 30，漏报 116，精确率 66.3%，召回率 33.7%。这是规则对公开行为标注的匹配率。可下载该 JSON 后在本地运行 `python examples/compare_local.py golden_set.json` 复核。

## 可选的模型评价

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
2. 优先定位双方共同出现的连续片段。若没有匹配，在用户消息中寻找相对于周围重复内容更独特的 12 个 token 窗口。没有明显差别时截首尾。分片不拼成连续原话。具体规则见 [compact.py](titl_eval/compact.py)。
3. 模型最多提取两条具体贡献。代码核验用户原话及可选的助手采纳原话都出自发出的同轮片段。十一项行为各指向一条用户消息，未见证据记为 `null`。可据此定位原文复核，不能把观察数折算成个人绩效或边际贡献。
4. 片段可能漏掉前文已有的想法、被忽略的纠错和没有重复原词的采纳。用 [test_gateway.py](tests/test_gateway.py) 把同一个修正金额依次放到 10 个轮次的大段重复文本中间，助手照引和未照引两组各取到 10/10。该试验只检查金额是否进入提示。日常任务的召回率、模型判读准确率以及中文岗位适用性尚未测量。

### 批量任务的异常处理

每个非空输入行在标准输出得到一条结果。单次进程内同 ID 同内容标记 `duplicate`，同 ID 内容变化标记 `id_conflict`，均不再请求。跨进程去重由接入方负责。标准错误输出汇总 JSON，分别给出状态数、预留量、调用量和实际开销。分母取对应的计划或已请求任务正文之和，未入样和被跳过的任务不稀释比例。任一已请求任务用量不全时，批次总用量及实际占比为 `null`。遇到非法记录、ID 冲突、不完整结果、用量缺失或超支，批处理返回退出码 2。请只处理异常条目，避免整批重跑。

## 原始算法和接入范围

| 工具 | 上游如何评价 | 这里如何使用 |
| --- | --- | --- |
| [HVA 0.1.0a1](https://github.com/kling01/human-value-allocation/tree/c377c2b05b5443bfa6a1f302c2c0085951906e62) | [评分规则](https://github.com/kling01/human-value-allocation/blob/c377c2b05b5443bfa6a1f302c2c0085951906e62/src/human_value/evaluator.yaml)让模型逐轮对比此前历史、当轮用户消息和下次用户介入前的响应，识别目标、信息、约束、纠错、决策、检验。每轮 0 或 1 表示有无具体贡献，类别可并存 | 使用原模板、会话校验和[原话校验函数](titl_eval/hva_core.py)。报告列出来源、后续反应及未决轮次。采纳也可能导致错误。只有 `--review` 提供同 ID 的合格对照时才给 `marginal.delta`，即人机验收分减纯 AI 验收分 |
| [CodeFluent](https://github.com/frederick-douglas-pearce/codefluent/tree/3bf1bba6ceb730361d0c0dd1bbdf454edfeaba67) | [v2.1 模板](titl_eval/codefluent-v2.1.md)让模型判断 11 项协作行为、6 类编程互动模式之一和任务类型。[后端](https://github.com/frederick-douglas-pearce/codefluent/blob/3bf1bba6ceb730361d0c0dd1bbdf454edfeaba67/webapp/main.py)分别保留模型总分和按行为计算的有效分 | 使用原模板、[校验和聚合函数](titl_eval/codefluent_core.py)。按默认上限取前 20 条用户提示，每条前 2,000 字符，报告省略量。无工作区加分，`effective_score = round(100 × 命中数 / 11)`。单列模型给的 `overall_score`。不足 3 条标低置信，缺失布尔值整次未决 |

两套上游均为 MIT 许可，授权全文分别随对应的核心模块保留。模板原样打包，评分核心抽取自固定提交。TiTL 自行实现会话拆分、成本预检、抽样和统一的网关请求。CodeFluent 原本面向 Claude Code，通用网关缺少的编辑器信号标成未知，提示文字做标签转义，不继承共享配置。不同模型、中文任务和非编程岗位都需要对照人工样本校准。行为覆盖率不自动折算为四级能力，单次观察不直接用于员工定级。

## 两个原版引擎的 token 成本

构造 10 轮等长对话，用户占可见正文的 10%。逐次用 `o200k_base` 数实际构造的提示文本，包括模板及 HVA 各轮的历史前缀。最后一列给 11 次调用各留 1,024 个输出 token。[可复现用例](tests/test_gateway.py)使用重复字符串控制长度，只测开销，不代表真实任务分布。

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

## 独立验收与人工复核

原有 `titl-eval` 命令继续离线读取去标识 JSON，汇总已验收的终稿和已复核的观察。业务加权仅供试算。

### 快速开始


在仓库根目录使用 Python 3.12–3.14。Windows 的激活命令为 `.venv\Scripts\Activate.ps1`。

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
python -m titl_eval examples/quote.json
python -m titl_eval examples/quote.json --weighted --html reports/quote.html
python -m titl_eval --profiles
```

`--json` 输出结构化报告。HTML 文件名必须是新路径。报告中可以切换业务查看权重变化。`local/` 和 `reports/` 在忽略列表中，请在本地保留私有记录。

### 怎么看示例

[模拟报价](examples/quote.json)包含 4 个可比较任务和 8 条行为复核记录。纯 AI 通过 2/4，人机通过 3/4，差值为 **+25 个百分点**。Q01 和 Q04 修正漏算，Q02 都识别了豁免，Q03 人误用过期条款。四项行为均值 **2.75/4**。两组答案和人工观察都是构造数据，不能据此评价员工。[独立计费脚本](examples/verify_quote.py)可以复核 4 对输出。

### 旧版复核短评的预算

将原任务中去重的可见文本记为 T。新增量只算为评价产生的所有调用。**已有合格终稿、自动验收和经过人工复核的行为记录时，本地汇总新增 0 个模型 token**。这不抵扣人工时间。

以下只估算给两项结果补一份 AI 复核草稿的开销。**448 token 的例子不含上述两套会话分析。**使用[固定的模拟研发记录和短评](titl_eval/budget.py)，按 `o200k_base` 分段计数。短评指令 158、验收摘要 34、行为证据 119，输入合计 311，示例输出 137。精简一次共 **448**。全文路径用 T 取代 119 个行为证据 token，仍保留验收摘要。若重跑对照，额外加 B，表中假设 B = T，仅用于敏感性分析。

| 一次合并复核 | T = 20,000 | T = 30,000 |
| --- | ---: | ---: |
| 复用独立终稿，已有行为证据 | 448（2.24%） | 448（1.49%） |
| 重跑等长纯 AI 终稿，已有行为证据 | 20,448 | 30,448 |
| 复用独立终稿，复核时通读全文 | 20,329 | 30,329 |
| 重跑等长纯 AI 终稿，复核时通读全文 | 40,329 | 60,329 |

**这些是分词结果和情景估算。** 本例没有执行新的代理任务。B 要用独立代理的累计输入输出计算，多轮重传、工具输入及重试可能让它高于 T，独立任务也可能更短。模板、额外推理、抽取摘要和模型裁判只要发生，就应再计入，避免重复计算已经包含在输出里的推理 token。缓存命中可降低账单，单独报告折扣。金额和 token 比例可能不同。

以 5% 为预算示例，短评后分别只剩 552 和 1,052 个 token 给对照、提取及其他环节。日常工作记录可直接进入复核，昂贵的独立基线按任务分层随机抽样。只在配对成功的样本上报告增量及覆盖率。未抽到的单据仍然没有当次贡献分。新模型、工具或预算上线后，应检查旧对照是否还能匹配。

```sh
python -m pip install '.[count]'
python -m titl_eval.budget
python -m titl_eval.budget --tokens 25000 --baseline 6000 --extraction 500 --other 100
```

计数器首次使用可能下载公开词表，无需模型密钥。第二条预算命令指定 B = 6,000，证据提取额外 500，其他额外 100，精简路径共 7,048。计数器独立于评分工具。真实账本字段见[录入说明](docs/guide.md)。

### 独立验收和人工观察的方法来源

| 目标 | 原始来源和公开范围 | 本项目如何实现 |
| --- | --- | --- |
| 当次边际贡献 | [KPMG 与 UT Austin 的现场研究](https://kpmg.com/us/en/media/news/shaping-early-career-success-in-the-age-of-ai.html)和[校方公告](https://news.mccombs.utexas.edu/research/shaping-early-career-success-in-the-age-of-ai/)报告了 523 名职业早期员工的实验。先建立纯 AI 基线，再与使用同一 AI 的人机表现比较 | 借用对照设计，使用独立终稿、相同资料和验收标准。逐单相减后等权平均，保留负值。匹配规则和成本记录由本项目制定 |
| AI 驾驭能力 | [Zapier 招聘实践](https://zapier.com/blog/raising-ai-fluency-bar-in-hiring/)公开心态、策略、构建和责任四个维度。[素养说明](https://zapier.com/blog/ai-fluency/)描述四级行为。[公司介绍](https://zapier.com/resources/events/how-zapier-made-ai-fluency-part-of-the-job-from-rubric-to-rollout)涵盖招聘、入职和绩效标准 | 按岗位选实操样例，人工给出行为证据和等级。[中文观察表](docs/guide.md)及数字化、等权、最低观察次数都是本项目的试验选择 |

核对至 2026-12-27，以上两份实践都有公开实施细节。我们未找到与相应现场实验或招聘量表配套的官方开源评分实现。仓库的两项计算、四级数字化、证据门槛、预算模板和权重都是独立实现，未获两家认证。项目未宣称评估成本已最优。

## 业务权重

按旧版前两项之比重新归一化。当次权重取最接近的整数百分比，正好居中时取偶数，另一项用 100% 减去前者。都是试点假设，未做岗位效度校准。

| 业务 | 配置键 | 当次边际贡献 | AI 驾驭能力 | 取舍依据 |
| --- | --- | ---: | ---: | --- |
| 通用 | `general` | 57% | 43% | 兼顾当次结果和可复核的操作行为。 |
| AI 科研 | `research` | 69% | 31% | 对照独立实验结果，同时检查方法选择和复测。 |
| 软件研发 | `engineering` | 62% | 38% | 验收回归与正确性，同时复核工具选择和测试设计。 |
| 产品 | `product` | 62% | 38% | 先验收需求取舍与遗漏，复查关键假设。 |
| 售前与方案 | `presales` | 65% | 35% | 客户条款各异，优先发现漏项和不当承诺。 |
| 销售与客户成功 | `sales` | 61% | 39% | 核对客户要求与承诺，复用空间受个案限制。 |
| 交付与运维 | `delivery` | 64% | 36% | 优先验收变更和恢复，再验证操作手册迁移。 |
| 客服与运营 | `support` | 54% | 46% | 兼顾本单解决情况和核查、升级处理。 |
| 财务与计费 | `finance` | 59% | 41% | 重点检查账单差错、独立复核及例外处理。 |
| 法务与合规 | `legal` | 56% | 44% | 条款适用范围与责任判断优先，谨慎迁移。 |
| 行政与人事 | `admin` | 50% | 50% | 关注办理准确性、权限核验和标准流程复用。 |
| 内部自动化 | `automation` | 56% | 44% | 关注自动化是否改善结果，以及如何处置异常。 |

通过 `--profile research` 切换，或复制 [profiles.json](titl_eval/profiles.json) 调整后用 `--config local/profiles.json` 加载。必须恰好两个非负整数且和为 100。

### 试算约定

当次验收差 M 在 −1 至 1 之间，映射为 50 × (1 + M)。行为均值 F 在 1 至 4 之间，映射为 100 × (F − 1) / 3。按两项业务权重相加。售前样例 65% 与 35%，结果 **61.04**。把序数等级视作等距仅为试算约定。证据不足或对照不齐时不出综合值。结果不用于自动定薪或跨岗排名。

### 从 0.1 迁移

保留原始记录。用副本移除旧版顶层 `asset` 与 `reuse`，将 `schema_version` 设为字符串 `"2"`，并更新自定义权重。只有两项数据的版本 1 文件仍可读取。旧版技能评测、外部导入和相关依赖已移除。如需查历史方法，可从 Git 历史读取旧版。

## 验证

```sh
python -m pip install '.[gateway]'
python examples/verify_quote.py
python -m unittest discover -s tests -v
```
