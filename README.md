# TiTL Eval

**人给 AI 带来了什么？** 在同一份报告里，分别看人机协作如何改变交付、一个人怎样驾驭 AI，以及一条经验能否在下一批任务中继续奏效。

这是独立的离线评估项目。安装后可用模拟报价跑通全流程，无需模型密钥。程序只读指定的 JSON，不抓取聊天记录、发起代理调用或上传资料。建议使用去标识化的验收记录和内部证据编号。

## 快速运行

需要 Python 3.12–3.14。在仓库根目录运行以下命令。Windows 上可用 `.venv\Scripts\Activate.ps1` 激活虚拟环境。

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
python -m titl_eval examples/quote.json
python -m titl_eval examples/quote.json --weighted --html reports/quote.html
```

打开生成的 HTML，切换业务可看权重和试算值如何变化。程序不会覆盖已有报告。再次运行请给新文件名。用 `--json` 输出结构化结果，或运行 `python -m titl_eval --profiles` 列出全部业务。

### 如何读这份模拟报价

| 问题 | 结果 | 能核对的证据 |
| --- | --- | --- |
| 本次交付是否改善 | 纯 AI 通过 2/4，人机通过 3/4，提升 25 个百分点 | Q01 补上最低用量，Q02 两组都识别豁免，Q03 人误用了过期条款，Q04 人纠正了漏算 |
| 能否稳定用好 AI | 4 项人工复核均值为 2.75/4 | 两个任务共 8 项观察，流程构建为 2，其余为 3。可先改进可重复性 |
| 经验能否迁移 | 禁用通过 6/10，启用通过 8/10，提升 20 个百分点 | 8 个应触发案例中 7 个触发。H04 退化，H05 漏触发。95% 配对自举区间为 −30 至 +60 个百分点，覆盖零 |

样例中的两组答案和人工观察均为构造数据。[独立计费检查](examples/verify_quote.py)能复核 14 对答案。NVIDIA 的外部指标工具处理了配对分数，示例没有真实代理调用，也没有验证员工表现。另一个模拟账本记录 15 单适用、12 单复用，扣去维护和返工后净省 24 分钟，额外推理费 0.35 美元。它与留出实验分开。

## 方法从哪里来

| 目标 | 原始来源和公开范围 | 本项目如何实现 |
| --- | --- | --- |
| 当次边际贡献 | [KPMG 与 UT Austin 的现场研究](https://kpmg.com/us/en/media/news/shaping-early-career-success-in-the-age-of-ai.html)和[校方公告](https://news.mccombs.utexas.edu/research/shaping-early-career-success-in-the-age-of-ai/)报告了 523 名职业早期员工的实验。先建立纯 AI 基线，再与使用同一 AI 的人机表现比较 | 借用对照设计，使用独立终稿、相同资料和验收标准。逐单相减后等权平均，保留负值。匹配规则和成本记录由本项目制定 |
| AI 驾驭能力 | [Zapier 招聘实践](https://zapier.com/blog/raising-ai-fluency-bar-in-hiring/)公开心态、策略、构建和责任四个维度。[素养说明](https://zapier.com/blog/ai-fluency/)描述四级行为。[公司介绍](https://zapier.com/resources/events/how-zapier-made-ai-fluency-part-of-the-job-from-rubric-to-rollout)涵盖招聘、入职和绩效标准 | 按岗位选实操样例，人工给出行为证据和等级。[中文观察表](docs/guide.md)及数字化、等权、最低观察次数都是本项目的试验选择 |
| 知识资产 | [NVIDIA SkillEvaluator](https://github.com/NVIDIA/SkillEvaluator/tree/v1.5.0) 发布了 Apache-2.0 代码。[Tier 3](https://docs.nvidia.com/skills/skillevaluator/tier3-results)比较启用与禁用技能的表现，[CLI](https://docs.nvidia.com/skills/skillevaluator/cli-reference)也支持导入外部指标 | 固定 1.5.0，直接调用其[外部指标模块](https://github.com/NVIDIA/SkillEvaluator/blob/v1.5.0/src/skillevaluator/tier3/external_metrics.py)和[配对统计模块](https://github.com/NVIDIA/SkillEvaluator/blob/v1.5.0/src/skillevaluator/tier3/harbor/stats.py)。也可读取完整运行的 [result.json](https://docs.nvidia.com/skills/skillevaluator/reports)。版本归属、工单和净节时另记 |

KPMG 与 Zapier 的材料支持上述实践，未披露可直接复用的完整内部评分程序或最优成本方案。这里没有使用这两家的内部代码。三项组合、样本门槛、归一化、业务权重均由本项目提出，未经三家机构认证或真实业务校准。

## 业务权重

三个数依次是 **当次边际贡献、AI 驾驭能力、知识资产**。每行合计 100%。表中比例是试点起点。先固定岗位职责与验收标准，再用留出的业务结果检查权重是否合理。

| 业务 | 配置键 | 当次边际贡献 | AI 驾驭能力 | 知识资产 | 取舍依据 |
| --- | --- | ---: | ---: | ---: | --- |
| 通用 | `general` | 40% | 30% | 30% | 先看交付变化，再等量观察操作与复用。 |
| AI 科研 | `research` | 45% | 20% | 35% | 看独立实验改进和他人复现实验的效果。 |
| 软件研发 | `engineering` | 40% | 25% | 35% | 合并前看回归与正确性，合并后看工具复用。 |
| 产品 | `product` | 50% | 30% | 20% | 先验收需求取舍与遗漏，复查关键假设。 |
| 售前与方案 | `presales` | 55% | 30% | 15% | 客户条款各异，优先发现漏项和不当承诺。 |
| 销售与客户成功 | `sales` | 55% | 35% | 10% | 核对客户要求与承诺，复用空间受个案限制。 |
| 交付与运维 | `delivery` | 45% | 25% | 30% | 优先验收变更和恢复，再验证操作手册迁移。 |
| 客服与运营 | `support` | 35% | 30% | 35% | 兼顾本单解决与同类工单的后续表现。 |
| 财务与计费 | `finance` | 50% | 35% | 15% | 重点检查账单差错、独立复核及例外处理。 |
| 法务与合规 | `legal` | 50% | 40% | 10% | 条款适用范围与责任判断优先，谨慎迁移。 |
| 行政与人事 | `admin` | 35% | 35% | 30% | 关注办理准确性、权限核验和标准流程复用。 |
| 内部自动化 | `automation` | 25% | 20% | 55% | 价值集中在后续独立任务，另查维护与返工。 |

可复制 [profiles.json](titl_eval/profiles.json) 调整权重，通过 `--config local/profiles.json` 加载。用 `--profile support` 临时切换业务。每项须为 0–100 的整数。程序拒绝权重数目不符、负数或总和偏差。

### 加权试算

默认保留三项原始证据。加 `--weighted` 才生成综合试算值。设当次增量为 M、四维平均等级为 F、知识资产增量为 K。试算先把三项映射到 0–100，再做加权平均。

```text
当次  = 50 × (1 + M)
驾驭  = 100 × (F − 1) / 3
资产  = 50 × (1 + K)
试算  = (权重1 × 当次 + 权重2 × 驾驭 + 权重3 × 资产) / 100
```

售前示例使用 55%、30%、15%，结果为 **60.88**。零增量映射到 50。把序数等级当作等距、把不同来源的分值放在同一标尺上，都属于人为约定。缺项、当次对照不齐、留出配对不齐或没有确认的正例触发时，程序不出试算值，也不重新分摊权重。不要用它自动定薪、评价单次发言或跨岗排名。

## 直接使用 NVIDIA

**已有验收记录。** 项目默认走这条路径。以下命令额外导出标准输入，用官方 CLI 独立复算。输出目录需要是新目录。

```sh
python -m titl_eval examples/quote.json --export-nvidia reports/checks.json
skillevaluator tier3 import-metrics reports/checks.json -o reports/nvidia-checks
```

核对 `external_metrics.json` 中的 `custom_lift.business_acceptance.delta` 和配对数。预期为 0.2 和 10。外部验收增量与官方原生 Overall Skill Lift 使用不同评分定义，禁止把前者写成后者。

**运行真实代理。** 仓库附带 [报价技能](skills/quote-review/SKILL.md)和 [10 个评测案例](skills/quote-review/evals/evals.json)。先检查配置。完整运行需单独准备隔离环境和模型服务，可能产生费用。[原生接入步骤](docs/guide.md#原生运行)说明如何固定模型、预算、运行号和数据集摘要。

```sh
python -m pip install 'skillevaluator[tier3]==1.5.0'
skillevaluator tier3 validate skills/quote-review --strict --json
```

## 成本与复核

- 优先复用已经完成、资料和运行条件一致的 AI 独立终稿。草稿、人工干预后的回放和不同资料的比较保留排除原因。
- 用业务脚本先验收，再复核异常和随机普通样本。无需给每轮对话额外调用模型。抽样与盲审由业务方安排。
- 保留工时、token、美元和质量四类记录。未知成本保持空值。用 `eligible` 记录全部适用任务，避免只观察成功调用。
- 真实资料放入本地忽略目录 `local/`。仅提交模拟数据。可依据匿名任务编号复核、纠正输入并重新出报告。

## 验证

```sh
python examples/verify_quote.py
python -m unittest discover -s tests -v
```

[输入字段与评分说明](docs/guide.md) · [示例 JSON](examples/quote.json) · [业务配置](titl_eval/profiles.json) · [NVIDIA 适配器](titl_eval/nvidia.py)
