# 多渠道读取与授权

`titl-channels` 是公司后台可调用的读取入口。公司 IT 负责身份、授权策略、原系统接口和结果分发。TiTL 先核对整份请求的权限，再读取指定材料，按来源分析。正式入口不接受用户在请求中填写读取人、令牌、文件路径或数据源地址。

## 用模拟数据试跑

在仓库根目录安装。安装后，两个演示命令均不访问网络。模拟清单指向仓库内的测试文件，只有本地演示才接受 `--demo-reader`。

```sh
python -m pip install .
titl-channels examples/channels-summary.json --policy examples/channels-policy.json \
  --demo examples/channels-demo.json --demo-reader lead -o reports/summary.md
titl-channels examples/zoom-request.json --policy examples/channels-policy.json \
  --demo examples/channels-demo.json --demo-reader reviewer -o reports/zoom.md
```

| 模拟身份 | 申请 | 结果 |
| --- | --- | --- |
| `lead` | 四个渠道的汇总 | [汇总样例](../examples/channels-summary.md)，无正文 |
| `reviewer` | 12 月 15 日会议 `meeting-42` 的摘录 | [复核单](../examples/zoom-review.md)，可核对[纪要行号](../examples/zoom-minutes.txt) |
| `lead` | 同一场会议的摘录 | 拒绝，退出码 2，不创建结果文件 |
| `reviewer` | 同一员工的邮件或其他会议 | 拒绝，不调用正文读取接口 |

将第二条命令的读取人改为 `lead`，同时为 `-o` 指定一个新文件名，即可测试拒绝路径。已有文件不会被覆盖。

## 谁可以读取什么

[策略文件](../examples/channels-policy.json)由公司控制。缺省 `enabled` 只有 `ai`，缺省 `grants` 为空。示例为了演示才显式打开四个渠道。只做人机协作试点时保持默认渠道，并只为获准的人员和 AI 工作区配置授权。

- 每个授权绑定读取人 `reader`、被评员工 `subject`、数据时段、可查看的内容和一组精确的 `channel + resource`。资源 ID 可指 AI 工作区、会议实例、Slack 频道或邮件线程。使用公司映射的不含姓名或邮箱的 ID。一个策略只服务一个租户。
- [请求](../examples/zoom-request.json)中的每个资源都要有一条完整覆盖该次读取的授权。任一资源越权，整批拒绝。时间为带时区的 ISO 8601，含开始时刻、不含结束时刻。时间范围约束记录发生时间，令牌期限与权限撤销由公司身份系统管理。
- `summary` 允许查看评分结果和外部渠道的分类计数，不能查看原文。`evidence` 包含汇总权限，还可查看匹配的外部文本摘录。若获准读取 AI 摘录，可在请求中附 `claim` 搜索人机对话。陈述只在本地使用，不发给渠道接口或写入审计事件。
- `profiles` 可按员工指定原报告的岗位配置，缺省为 `general`。员工请求不能选择自己的权重。

## 约定的 IT 接口

下面两个路由是本项目为公司网关约定的接口。原系统的鉴权、分页和文本转换由公司适配器处理。TiTL 不直接登录 Zoom、Slack 或邮箱。

```sh
python -m pip install '.[channels]'
# 由受控后台注入 TITL_CHANNELS_URL 和 TITL_CHANNELS_TOKEN
titl-channels local/request.json --policy local/policy.json -o reports/result.json
```

基址为 HTTPS，例如 `https://it.example/v1`。每次请求都发送同一读取人的 Bearer 令牌，禁止跳转。不要复用模型网关密钥。

1. `GET /me` 由网关验证令牌并返回 `{"tenant":"demo","reader":"reviewer"}`。身份应对应实际查看结果的人。后台服务账号应使用经验证的委托身份。
2. 核对本地策略后，对每个资源调用一次 `POST /records`。传入的时间已统一到 UTC。公司服务应再次根据令牌和原系统权限限制返回范围。

```json
{
  "tenant": "demo", "reader": "reviewer", "subject": "worker-17",
  "channel": "zoom", "resource": "meeting-42", "view": "evidence",
  "start": "2026-12-14T16:00:00Z", "end": "2026-12-15T16:00:00Z"
}
```

Zoom 适配器可将会议系统生成的 UTF-8 文本纪要放进 `text`。无需录音、视频或参会人通讯录。返回示例为一段缩短的模拟纪要。

```json
{
  "complete": true,
  "records": [{
    "tenant": "demo", "subject": "worker-17",
    "channel": "zoom", "resource": "meeting-42", "id": "minutes-42",
    "at": "2026-12-15T10:00:00+08:00",
    "text": "会议决定采用合同 A 的最低收费。\n后续步骤\n成员甲补充边界测试。"
  }]
}
```

| 渠道 | 单条记录正文 | 分析 |
| --- | --- | --- |
| `zoom` | 一份文本纪要 | 查找决策、待办、风险和原文行号 |
| `slack` | 一条获准的消息正文 | 同上，不拉取整条线程 |
| `email` | 一封获准的邮件纯文本正文 | 同上，忽略以 `>` 开头的引用行 |
| `ai` | [网关会话](../examples/local.json)放入 `session`，可选同批 [Delta 回执](../examples/appeal-delta.json)放入 `delta` | 复用一页报告及申诉逻辑。只有整批都带原回执才复算 C |

AI 记录的 `id` 要等于会话 ID，若含 `started_at`，须与记录时间一致。混用有回执和无回执的 AI 记录会拒绝整批。TiTL 会再次检查每条返回记录的租户、员工、资源和时间。相同渠道、资源和记录 ID 只处理一次，内容冲突会报错。每次可请求 1 至 32 个资源，每个资源至多 2,000 条记录，单次 HTTP 响应上限 16 MB，每条外部文本至多 20 万字符。网关未读完所有页时应返回 `complete: false`，TiTL 会停止并提示重试更小的范围。

### 嵌入已有后台

已有内部接口时，可直接在 Python 中传入读取函数。下面的 `read_minutes` 模拟已获授权的 Zoom 文本接口，返回与 HTTP 相同的对象。真实部署时从登录会话获取身份，策略由服务端加载。

```python
from pathlib import Path
from titl_eval.channels import analyze
from titl_eval.models import read_json

def read_minutes(scope):
    if (scope["channel"], scope["resource"]) != ("zoom", "meeting-42"):
        raise PermissionError
    return {"complete": True, "records": [{
        "tenant": "demo", "subject": "worker-17", "channel": "zoom",
        "resource": "meeting-42", "id": "minutes-42", "at": "2026-12-15T10:00:00+08:00",
        "text": Path("examples/zoom-minutes.txt").read_text(encoding="utf-8"),
    }]}

events = []
result = analyze(
    read_json(Path("examples/zoom-request.json")),
    identity={"tenant": "demo", "reader": "reviewer"},
    policy=read_json(Path("examples/channels-policy.json")),
    fetch=read_minutes, audit=events.append,
)
assert result["context"]["zoom"]["candidates"] == {"decision": 1, "action": 2, "risk": 1}
```

## 结果与边界

- `context` 按渠道汇总，按中英文标题和关键词提取候选句。JSON 摘录带资源、记录 ID、时间和行号，每渠道最多展示 100 条，每条 320 字符。简写、否定、引用和纪要中的错误可能导致误判。多人会议里的提及、任务指派和执行结果需要分别核实。
- `ai_scorecard` 只使用原 AI 会话和既有回执。可直接交给 `titl_eval.scorecard.render` 生成原版一页报告。没有 AI 会话时为 `null`。外部记录不伪装成用户发言，不加入 F、C、S，不发给模型。`calls` 与 `total_tokens` 只计算本次模型调用，均为 0，不含原纪要生成和 IT 接口成本。
- 汇总默认以 JSON 输出。摘录请求必须用 `-o` 新建受控的 Markdown 或 JSON 文件，标准输出只给出文件路径和数量。POSIX 文件权限为仅所有者可读写。标准错误流记录授权检查结果与范围，不含正文、申诉陈述或令牌。生产环境应将事件交给受控的审计系统。
- 此入口在可信后台运行。不要让最终用户自选策略、适配器、身份或输出路径。汇总查看者不会收到原文，但分析进程仍会接触授权材料。上游应裁剪无关参会人信息、邮件引用、附件和越界内容，尤其要处理跨时段会话及粘贴到 AI 中的其他渠道内容。现有直接读文件的 CLI 不拦截文件系统访问，原文件和已生成的报告仍由 IT 控制。
