# TiTL Eval

**人的介入使交付结果改善了多少？工作中体现了哪些 AI 协作行为？** 版本 0.3 新增 HVA 和 CodeFluent 会话分析。独立验收差仍是当次边际贡献的依据。行为信号可供复核，缺失项保留「未测」。

## 接到公司的 token 网关

用 Python 3.12–3.14 在后台运行。员工端无需安装扩展。任务结束后由网关去重、去标识并按顺序导出一份会话，交给异步工作进程。模型调用独立计费，网关应按评价服务的凭据或路由过滤自身请求，避免循环评价。

```sh
python -m pip install '.[gateway]'
mkdir -p local
cat > local/session.json <<'JSON'
{
  "id": "Q01",
  "messages": [
    {"id":"u1","role":"user","content":"请核对这笔报价，列出费用明细。"},
    {"id":"a1","role":"assistant","content":"商品 80 元，合计 80 元。"},
    {"id":"u2","role":"user","content":"合同 A 约定最低收费 100 元，请重新计算。"},
    {"id":"a2","role":"assistant","content":"商品 80 元，按最低收费条款合计 100 元。"}
  ]
}
JSON
titl-gateway local/session.json --review examples/quote.json
titl-gateway local/session.json --budget-tokens 1250
```

以上只做预检。第一条命令从模拟验收记录中读取同 ID 的对照，第二条演示预算不足时跳过。首次分词可能下载公开词表，隔离网络可在构建镜像时预热 `o200k_base` 并保留 `TIKTOKEN_CACHE_DIR`。

- 输入只接受 `id` 和 `messages`。消息含唯一 ID、角色和纯文本，角色可为 `user`、`assistant`、`tool`、`system`。一个 ID 对应一项任务，采用上游边界。沿用 HVA 预览限制，每份最多 50 条用户消息和 20 万字符。不要把网关重复传输的历史拼接成新消息。
- `--run` 才提交模型请求。由密钥管理系统注入 `TITL_BASE_URL`（含 API 前缀，如 `https://gateway.example/v1`）、`TITL_API_KEY` 和 `TITL_MODEL`。接口须兼容 Chat Completions 及 JSON 对象输出。远程地址须使用 HTTPS，本机回环可用 HTTP。每次请求至多生成 1,024 token，无自动重试。
- `--engine hva` 或 `--engine codefluent` 可单独运行，默认两者都跑。Python 入口为 `titl_eval.gateway.analyze(session, engine="both", run=True)`。只处理获准传入指定网关的记录。程序不自动脱敏，HVA 会发送历史中包括工具、系统在内的文本。报告含原话和模型解释，应限制访问与留存。
- 输出 JSON 包含 `plan`、`marginal`、所选引擎的结果和本次 `evaluation_usage`。预算预检、未入样和预算超限均不请求模型。格式错误保留未决项，传输失败停止后续请求。结果不完整返回退出码 2。用量缺失时总用量为 `null`，已知用量仍保留在各调用中。网关重投消息时请按任务、内容版本、模型和评分版本去重。

## 原始算法和接入范围

| 工具 | 上游如何评价 | 这里如何使用 |
| --- | --- | --- |
| [HVA 0.1.0a1](https://github.com/kling01/human-value-allocation/tree/c377c2b05b5443bfa6a1f302c2c0085951906e62) | [评分规则](https://github.com/kling01/human-value-allocation/blob/c377c2b05b5443bfa6a1f302c2c0085951906e62/src/human_value/evaluator.yaml)让模型逐轮对比此前历史、当轮用户消息和下次用户介入前的响应，识别目标、信息、约束、纠错、决策、检验。每轮 0 或 1 表示有无具体贡献，类别可并存 | 使用原模板、会话校验和[原话校验函数](titl_eval/hva_core.py)。报告列出来源、后续反应及未决轮次。采纳也可能导致错误。只有 `--review` 提供同 ID 的合格对照时才给 `marginal.delta`，即人机验收分减纯 AI 验收分 |
| [CodeFluent](https://github.com/frederick-douglas-pearce/codefluent/tree/3bf1bba6ceb730361d0c0dd1bbdf454edfeaba67) | [v2.1 模板](titl_eval/codefluent-v2.1.md)让模型判断 11 项协作行为、6 类编程互动模式之一和任务类型。[后端](https://github.com/frederick-douglas-pearce/codefluent/blob/3bf1bba6ceb730361d0c0dd1bbdf454edfeaba67/webapp/main.py)分别保留模型总分和按行为计算的有效分 | 使用原模板、[校验和聚合函数](titl_eval/codefluent_core.py)。按默认上限取前 20 条用户提示，每条前 2,000 字符，报告省略量。无工作区加分，`effective_score = round(100 × 命中数 / 11)`。单列模型给的 `overall_score`。不足 3 条标低置信，缺失布尔值整次未决 |

两套上游均为 MIT 许可，授权全文分别随对应的核心模块保留。模板原样打包，评分核心抽取自固定提交。TiTL 自行实现会话拆分、成本预检、抽样和统一的网关请求。CodeFluent 原本面向 Claude Code，通用网关缺少的编辑器信号标成未知，提示文字做标签转义，不继承共享配置。不同模型、中文任务和非编程岗位都需要对照人工样本校准。行为覆盖率不自动折算为四级能力，单次观察不直接用于员工定级。

## 两个新引擎的 token 成本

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
