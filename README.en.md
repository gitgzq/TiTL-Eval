[简体中文](README.md) · **English**

<p align="center">
  <img src="assets/titl.webp" width="100%" alt="TiTL · Taste in the Loop. A fingertip lights up a point beyond the model’s convex hull.">
</p>

# TiTL Eval · Human contributions to AI-assisted work

**Use AI to keep reviewers’ power in check and make workers’ contributions more visible.**

When one person with AI can do work that once took a team, a single reviewer may have more say in who gets the next opportunity. To guard against favoritism, workers should have the right to review the evidence, add context, and challenge the outcome, including any score assigned by AI.

TiTL Eval turns an employee’s interactions with AI into a one-page report. It scores **how well the employee uses AI** and **what the employee adds**, then combines the two scores using weights set by the team.

| Dimension | What it measures | Method |
| --- | --- | --- |
| AI fluency $F$ | How clearly the employee defines tasks, delegates work, checks results, and corrects mistakes. | Uses the open-source scoring rules from Felipe Guarín’s [AI Fluency 2.1.0](https://github.com/Feloguarin/ai-fluency/tree/f9cf06eb278db763fa4065bb38c661ba624c0674). |
| Marginal cognitive contribution $C$ | What useful judgments the employee adds beyond the AI’s independently predicted next step, given the same context and budget. | Inspired by Brian Andrew Digate’s [patent application on counterfactual attribution](https://patents.google.com/patent/US20260332437A1/en). TiTL predicts the next step and filters out overlapping ideas. |

> Preparing with another AI tool is part of the work, much like using AI to organize your thoughts before a meeting. The contribution score measures what someone brought to this exchange. The conversation alone cannot establish who first had the idea.

## Role weights

Both scores range from 0 to 100. Each team chooses the weight $\alpha$ for AI fluency. The remaining weight goes to marginal cognitive contribution.

$$
S=\alpha F+(1-\alpha)C,\qquad 0\leq\alpha\leq 1
$$

| Team | `--profile` | AI fluency $F$ | Marginal cognitive contribution $C$ |
| --- | --- | ---: | ---: |
| Research and development | `research` | 30% | 70% |
| Software engineering | `engineering` | 50% | 50% |
| Administration and support | `admin` | 70% | 30% |
| Product | `product` | 40% | 60% |
| IT operations | `delivery` | 60% | 40% |

These starting weights have not been validated against job performance. To customize them before installation, edit `weights` in [profiles.json](titl_eval/profiles.json). Enter two nonnegative integers that add up to 100, in **`[C, F]` order**.

## A case study from TiTL Eval’s own development

We reviewed 37 messages from the developer’s conversations with AI. The messages provided enough evidence to score two of the eight fluency behaviors in this retrospective. We also reviewed eight turns for marginal cognitive contribution. With the R&D weights, the overall score was **68.9 out of 100**.

With ideal cache reuse, we [estimated](docs/scorecard.md#评价额外消耗了多少-token) that prediction and scoring would require 2,408 additional tokens across the eight turns, or **5.59%** of the estimated 43,106 tokens in the original conversations. We did not measure actual usage.

<p align="center">
  <img src="assets/development-report.en.png" width="760" alt="TiTL Eval development review. AI fluency scored 86.4, marginal cognitive contribution scored 61.5, and the weighted score was 68.9 out of 100.">
</p>

## Generate a one-page report

From the repository root, run the following commands with Python 3.12–3.14. The [sample](examples/scorecard.json) uses synthetic data and requires no API key.

```sh
python -m pip install .
titl-report examples/scorecard.json --retrospective --profile engineering
```

The command writes an HTML report to `reports/` and prints JSON to standard output. For this sample, expect `F = 100`, `C = 50`, and `S = 75`. If either score is missing, `S` is `null`. When usage data is available, the report shows the additional tokens consumed, excluding cache reads, as a percentage of the original conversation.

The image above is an English translation. The built-in report template and detailed guides are in Chinese.

[AI fluency](docs/fluency.md) · [Marginal cognitive contribution](docs/delta.md) · [Reports and token accounting](docs/scorecard.md) · [Gateway integration](docs/gateway.md)

## How workers can challenge a review

Describe a contribution in your own words. `titl-appeal` searches the supplied conversations locally and exports a [Markdown brief](examples/appeal.md) with a one-sentence summary and the surrounding messages. If the original review already credited the contribution, it receives no additional weight.

```sh
titl-appeal examples/fluency.json --claim 'I proposed a limit of 3 retries'
```

Add `--report` with the original `titl-report` JSON and `--delta` with the original turn receipts, if used, to [check the reported figures](docs/appeal.md). The command makes no model calls and leaves the report unchanged.

## Control access to work records

`titl-channels` enables only AI conversations by default and requires an explicit grant. IT can grant access to Zoom meeting summaries, Slack messages and email by reader, employee, resource and time window. Summary access shows counts. Evidence access can include source excerpts and line numbers. External records never change F, C or the overall score.

[Integration and demo](docs/channels.md) · [Manager summary](examples/channels-summary.md) · [Authorized meeting excerpts](examples/zoom-review.md)
