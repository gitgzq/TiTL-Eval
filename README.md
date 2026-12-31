**简体中文** · [English](README.en.md)

<p align="center">
  <img src="assets/titl.webp" width="100%" alt="TiTL · Taste in the Loop，指尖在模型的凸包外点亮一个新点。">
</p>

# TiTL Eval · 人机协作中的员工评价

**用 AI 制衡评价者的权力，让劳动者的贡献更容易被看见。**

当一个人借助 AI 就能完成过去几个人的工作时，评价者的一句话可能决定谁能获得下一次机会。为减少人情和偏袒的影响，员工应有权核对依据、补充背景、质疑结论，包括 AI 给出的分数。

TiTL Eval 从人机协作记录中评估员工的 **AI 使用能力** 和 **边际认知贡献**，按职能加权，生成一页报告。

| 维度 | 衡量什么 | 方法来源 |
| --- | --- | --- |
| [AI 使用能力](docs/fluency.md) $F$ | 员工如何描述需求、分配任务、核验结果和纠正错误 | 采用 Felipe Guarín 的 [AI Fluency 2.1.0](https://github.com/Feloguarin/ai-fluency/tree/f9cf06eb278db763fa4065bb38c661ba624c0674) 开源规则 |
| [边际认知贡献](docs/delta.md) $C$ | 对照 AI 在相同上下文和预算下的独立预测，员工补充了哪些有价值的判断 | 借鉴 Brian Andrew Digate 的[反事实归因专利申请](https://patents.google.com/patent/US20260332437A1/en)，由 TiTL 实现下一步预测与语义差集 |

> 就像汇报前用 AI 梳理思路，先借助另一款 AI 做准备也是协作的一部分。贡献分衡量员工为这次协作补充了哪些判断。仅凭对话，无法认定想法最初来自谁。

## 职能权重

两项均按百分制计分。公司可根据岗位职责调整 AI 使用能力的权重 $\alpha$，边际认知贡献的权重为 $1-\alpha$。

$$
S=\alpha F+(1-\alpha)C,\qquad 0\leq\alpha\leq 1
$$

| 职能部门 | `--profile` | AI 使用能力 $F$ | 边际认知贡献 $C$ |
| --- | --- | ---: | ---: |
| 研发 | `research` | 30% | 70% |
| 软件工程 | `engineering` | 50% | 50% |
| 行政与支持 | `admin` | 70% | 30% |
| 产品 | `product` | 40% | 60% |
| 运维 | `delivery` | 60% | 40% |

以上为试算值，尚未用实际绩效数据校准。部署前可在 [profiles.json](titl_eval/profiles.json) 中修改 `weights`，按 `[C, F]` 顺序填写两个非负整数，合计 100。

## 用 TiTL Eval 评估本项目的开发过程

我们选取了项目开发期间的 37 条开发者发言，用 TiTL Eval 评估 AI 使用能力，并分析了其中 8 轮对话中的边际认知贡献。按研发岗位权重计算，综合得分为 **68.9 分**。

按理想缓存条件[估算](docs/scorecard.md#评价额外消耗了多少-token)，8 轮预测和判分需预留 2,408 个新增 token，约占原对话正文（估计 43,106 个 token）的 **5.59%**。本次回顾未实测用量。

<p align="center">
  <img src="assets/development-report.png" width="760" alt="TiTL Eval 开发过程回顾报告。AI 使用能力 86.4 分，边际认知贡献 61.5 分，研发岗位综合得分 68.9 分。">
</p>

## 生成一页报告

在仓库根目录用 Python 3.12–3.14 运行以下命令。模拟数据无需模型密钥。

```sh
python -m pip install .
titl-report examples/scorecard.json --retrospective --profile engineering
```

[一页报告](docs/scorecard.md)写入 `reports/`，展示可评的协作行为、个人新增判断和加权得分。任一维度缺分时暂不计算综合分。有实测数据时，页脚会列出评价新增 token 占原任务正文的比例。

完整指标和用量明细通过 JSON 输出。接入公司系统见[网关指南](docs/gateway.md)。

## 员工如何复核评价

员工可以指出一项具体贡献。`titl-appeal` 在本地查找原话和前后文，生成带一句话摘要的 [Markdown 复核单](examples/appeal.md)。例如，员工提醒 AI 合同有最低收费，原判已经计入这条判断，就不会重复加分。

```sh
titl-appeal examples/local.json --claim '我指出合同 A 约定最低收费 100 元' --delta examples/appeal-delta.json
```

带上原报告 JSON 可[核对具体分项](docs/appeal.md)。复核不调用模型，不改权重，也不覆盖原报告。

## 按权限接入工作记录

`titl-channels` 默认只启用人机对话，读取仍需授权。公司可按读取人、员工、具体会议或频道、时间段分别开放 Zoom 文本纪要、Slack 和邮件。汇总权限只展示统计，摘录权限可查看证据出处。外部记录供复核，不改变 F、C 或总分。

[试用模拟接口](docs/channels.md) · [主管看到的汇总](examples/channels-summary.md) · [获授权的复核人看到的会议摘录](examples/zoom-review.md)
