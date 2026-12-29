<p align="center">
  <img src="assets/titl.webp" width="100%" alt="TiTL · Taste in the Loop，指尖在模型的凸包外点亮一个新点。">
</p>

# TiTL Eval · 人机协作中的员工评价

TiTL Eval 从人机协作记录中评估员工的 **AI 使用能力** 和 **边际认知贡献**，按职能加权，生成一页报告。

| 维度 | 衡量什么 | 方法来源 |
| --- | --- | --- |
| [AI 使用能力](docs/fluency.md) $F$ | 员工如何描述需求、分配任务、核验结果和纠正错误 | 采用 Felipe Guarín 的 [AI Fluency 2.1.0](https://github.com/Feloguarin/ai-fluency/tree/f9cf06eb278db763fa4065bb38c661ba624c0674) 开源规则 |
| [边际认知贡献](docs/delta.md) $C$ | 对照 AI 在相同上下文和预算下的独立预测，员工补充了哪些有价值的判断 | 借鉴 Brian Andrew Digate 的[反事实归因专利申请](https://patents.google.com/patent/US20260332437A1/en)，由 TiTL 实现下一步预测与语义差集 |

## 职能权重

两项均按百分制计分。公司可根据岗位职责调整 AI 使用能力的权重 $\alpha$，边际认知贡献的权重为 $1-\alpha$。

$$
S=\alpha F+(1-\alpha)C,\qquad 0\leq\alpha\leq 1
$$

| 职能部门 | `--profile` | AI 使用能力 $F$ | 边际认知贡献 $C$ |
| --- | --- | ---: | ---: |
| 研发 | `research` | 31% | 69% |
| 软件工程 | `engineering` | 38% | 62% |
| 行政与支持 | `admin` | 50% | 50% |
| 产品 | `product` | 38% | 62% |
| 运维 | `delivery` | 36% | 64% |

以上为试算值，尚未用实际绩效数据校准。部署前可在 [profiles.json](titl_eval/profiles.json) 中修改 `weights`，按 `[C, F]` 顺序填写两个非负整数，合计 100。

## 生成一页报告

在仓库根目录用 Python 3.12–3.14 运行以下命令。模拟数据无需模型密钥。

```sh
python -m pip install .
titl-report examples/scorecard.json --retrospective --profile engineering
```

[一页报告](docs/scorecard.md)写入 `reports/`，列出各项得分、$F$、$C$ 和综合分 $S$，同时输出 JSON。任一维度缺分时，综合分留空。

在线评价的新增 token 预算默认为原任务正文的 **5%**，不含缓存读取。报告依据[网关回执](docs/gateway.md)列出含缓存读取和扣除缓存读取的实际开销占比。无回执时标为未测。
