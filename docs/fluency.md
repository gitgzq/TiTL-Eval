# AI 使用能力 · AI Fluency

这是[员工评价框架](../README.md)中权重为 $\alpha_d$ 的一项。采用 Felipe Guarín 的 [AI Fluency 2.1.0](https://github.com/Feloguarin/ai-fluency/tree/f9cf06eb278db763fa4065bb38c661ba624c0674) 统计八项习惯。以下报告提供校准 $F$ 的证据，五级量表本身不等于百分制分数。

每次只处理同一人的记录。先按人、岗位和工具版本在上游分批，再看哪些习惯有足够证据。程序无法从匿名任务 ID 识别不同的人。试验性等级描述日志中可观察的行为，未经绩效效度验证，不能直接用于定薪或人员排名。

## 选一种输入

### Claude Code 原始日志

```sh
titl-fluency --claude-code local/one-session.jsonl
titl-fluency --claude-code "$HOME/.claude/projects/PROJECT_DIR" > local/fluency.json
```

输入一份日志，或一人的单个项目目录。目录模式仅读取这一层的 `*.jsonl`，跳过子目录。每份文件对应一次会话。程序按 `sessionId` 去重，缺少它时取文件名主体。同 ID 内容冲突、损坏的 JSON 或没有可分析的记录会报错。请避免混用不同导出版本或重复改名的副本。

标准输出是一份汇总 JSON。只读取指定输入，命令字符串仅供解析。程序不自动查找家目录、不复制原始日志、不启动代理，也不接入上游在线比较服务。报告省略原话、路径、工具输出和个人练习建议。分析过程会在内存中保留跨任务关联所需的片段。

### 公司网关

```sh
titl-fluency examples/fluency.json
mkdir -p local
titl-gateway - --engine ai-fluency --jsonl --budget-tokens 0 \
  < local/one-person.jsonl > local/tasks.jsonl 2> local/summary.json
```

批量输入每行是一项完整的[网关任务](../examples/fluency.json)，与 Claude Code 文件中每行一个事件的格式不同。`titl-fluency - --jsonl` 等价于上面的批量入口。标准输出逐任务给出证据，标准错误给出汇总。先检查退出码和 `needs_attention`。同 ID 同内容只计一次，不同内容或无效行使批次等级留空并返回 2。只聚合入样的唯一任务，跨批去重由调用方负责。

- 保留常规 `id`、`messages` 和可选的 `checks`。每份至多 50 次用户发言、20 万个正文字符。网关输出引用消息和任务 ID，请提前去标识。
- `tool_events` 按时间排序。每项必填 `name`，可附 `command`、`file_path`、`prompt`、`content`、`skill`、`subagent_type`、`result` 等文本和整数 `exit_code`。传入真实结果，不能靠助手回复中“已通过”几个字代替工具结果。缺失的结果保留未知。
- 用 `after` 指明触发工具的用户消息 ID。缺省时按最后一轮处理。多轮会话若顺序不全，跳过依赖先后关系的规划指标。网关简化格式把结果与调用配对，无法表达异步返回顺序。此类分析优先用原始日志。
- 需要跨日分析时同时提供会话的 `started_at`（ISO 8601 字符串，建议含时区）和去标识的 `project_id`。否则不计该任务的规则及步骤复用。只给文字时，无法据此还原编辑、交付、委派或测试的执行记录。
- `local` 继续输出项目的中英文候选行为。`ai_fluency` 独立沿用上游规则，主要覆盖英文、西班牙文，中文提示可能漏检。`marginal.delta` 仍需独立对照。AI Fluency 五级与原有人工四级量表没有换算关系。

Python 接口与 CLI 使用同一套逻辑。

```python
from pathlib import Path
from titl_eval.gateway import analyze, process_lines
from titl_eval.models import read_json

one = analyze(read_json(Path("examples/fluency.json")), engine="ai-fluency")
print(one["ai_fluency"]["habits"]["check_last_change"]["detail"])

with open("local/one-person.jsonl", encoding="utf-8") as rows, \
     open("local/tasks.jsonl", "w", encoding="utf-8") as out:
    summary = process_lines(rows, out, engine="ai-fluency", budget_tokens=0)
print(summary["ai_fluency"]["level_status"])
```

## 读懂八项习惯

| `ai_fluency.habits` 的键 | 统计机会 |
| --- | --- |
| `say_what_you_need` | 新任务开头是否说明目标、限制或背景，以及验收条件 |
| `plan_first` | 涉及至少 3 个不同项目文件或 6 次实质修改时，是否先规划 |
| `check_last_change` | 编程任务最后一次实质修改后是否有已完成的检查 |
| `exact_fixes` | 出现纠偏时，最后一次是否足够具体 |
| `rules` | 重复要求能否关联到已写入、后续可用的规则 |
| `saved_steps` | 多日重复流程是否使用已保存的步骤 |
| `check_handoffs` | 委派工作返回后是否又做了核验 |
| `check_before_sharing` | 推送、发布等操作前是否检查当前版本，大改动还要考虑复核 |

每项的 `x` 是命中次数，`n` 是有明确结果的机会数，`u` 是结果未知的机会数。`rate = x / n`，没有明确结果时为 `null`。`lo` 和 `hi` 为 90% Wilson 区间。只有 `n ≥ 20` 且 `coverage = n / (n + u) ≥ 80%` 的习惯满足 `enough`。覆盖率按该习惯可观察的机会计算，无法观察和确实没做要区分。

[上游等级审计](https://github.com/Feloguarin/ai-fluency/blob/f9cf06eb278db763fa4065bb38c661ba624c0674/docs/v2/level-audit.md)规定，2 级要求任意两项至少命中 25%。3 级要求最后修改后检查达到 55%、开场要求完整达到 30%、明确纠偏达到 60%。4 级把检查要求提高到 70%，并要求发布前检查达到 60%，有规则或步骤复用证据。5 级还要求委派核验达到 60%，规则和步骤两类证据齐全。所有门槛均基于各自足量的样本。

**TiTL 的显示规则**为每批至少两项习惯满足 `enough` 才显示上游等级。`level_status` 为 `insufficient_evidence` 或 `incomplete_batch` 时，`level` 为 `null`。`lower_bound` 表示现有证据只支持“至少该级”，保留 `level.at_least`。`measured` 表示按规则可确定当前等级。批次先合并任务证据再计算，各单的等级不做平均。

即使测试失败，执行过检查仍可计为一次核验。请同时读取 `check_last_change.detail` 中的 `passed`、`failed` 和 `unknown`。`requested` 与 `attempted` 表示识别到请求或尝试的次数，不能证明核验由谁主导。

## 成本与复现

离线基础包不加载分词器，`original_tokens` 留空。用 `o200k_base` 在测试中独立构造 2 万、2.5 万、3 万正文 token 的任务，再禁用网络、子进程和分词器调用，三次均为 0 请求、0 新增模型 token。该结论只涉及此进程，采集、人工审核、CPU 和 `titl-delta` 的成本另计。

- [上游源码](https://github.com/Feloguarin/ai-fluency/blob/f9cf06eb278db763fa4065bb38c661ba624c0674/insight.py)固定在 `f9cf06e`，评分版本 `2.1.0`。MIT 许可随[抽取模块](../titl_eval/_fluency_v2.py)保留。TiTL 负责只读输入、网关映射、去重、输出字段和证据不足时隐藏等级。
- 运行 `python -m unittest discover -s tests -p 'test_fluency.py' -v`。安装可选依赖 `.[count]` 后可运行长度回归测试。首次加载分词器可能需要预热词表。
- 可选的上游对照使用上述固定提交的本地检出目录。`python tools/check_fluency.py /path/to/ai-fluency` 使用上游合成日志，核对 13 组八项明细、等级和下界标记，涵盖 1–5 级及证据不足的情形。`python tools/vendor_fluency.py /path/to/ai-fluency/insight.py` 可在开发时重建抽取模块。两者都只接受固定版本。
