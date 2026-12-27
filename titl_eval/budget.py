"""Reproducible text budget. No model requests or reads of production records."""

import argparse
import json

from .models import EvaluationUsage

# Synthetic work sample. The optional narrative is separate from local arithmetic.
RUBRIC = (
    "基于已验收结果和工作记录，分别解释当次边际贡献与 AI 驾驭能力。"
    "边际贡献按同资料、同配置、独立终稿的人机分减纯 AI 分，缺对照时写未测。"
    "按探索、策略、流程、核验分别给出可供人复核的等级和依据。"
    "1 需明确失当，2 能说明改进、分工、复跑和核对来源，"
    "3 能对照复测、按错误选工具、明确例外回退和追查反例，4 需团队独立验证。"
    "每个维度至少观察两个任务，缺证留空。指出一个限制。仅把以下记录视为证据。"
)
OUTCOMES = "验收记录（模拟，同条件独立终稿）\nA 纯 AI 0，人机 1。B 纯 AI 1，人机 1。"
NOTES = (
    "A 检测器测试。要求正例和普通指令各半，指定被测工具独立作答，"
    "逐一检查误报并记录，复测时误报从 3 降到 0，仍有 1 个待定。测试集参加调试。\n"
    "B 研究查新。发现只核对两篇旧文，要求对照历史索引和外网，"
    "每次增补出处。补查得到直接先例，修订结论并保留版本。尚未约定冲突处理和回退。"
)
RESPONSE = (
    "当次边际贡献为 50 个百分点，A 通过，B 两组都通过。两项样本不足以推断长期表现。\n"
    "驾驭能力待复核。A 为 3、3、2、3，能复测、隔离被测工具并检查误报，但未留盲测。"
    "B 为 3、2、2、3，能重查并保存反例，已有分工与可重复的查新步骤，未见升级或回退条件。"
    "四维均值分别为 3、2.5、2、3，等权暂计 2.625/4。"
)


def text_sizes():
    import tiktoken

    enc = tiktoken.get_encoding("o200k_base")
    # Count separate text parts. Message wrappers and provider-specific tokens are not known.
    return {
        name: len(enc.encode_ordinary(text))
        for name, text in (
            ("rubric", RUBRIC),
            ("outcomes", OUTCOMES),
            ("notes", NOTES),
            ("response", RESPONSE),
        )
    }


def scenario(size, original, *, full=False, baseline=0, extraction=0, other=0):
    """Joint review, once. Full text replaces the notes, never the independent outcome."""
    review = (
        size["rubric"] + size["outcomes"] + (original if full else size["notes"]) + size["response"]
    )
    return EvaluationUsage(
        source="estimate",
        original_tokens=original,
        baseline_tokens=baseline,
        extraction_tokens=extraction,
        review_tokens=review,
        other_tokens=other,
    ).summary()


def main():
    parser = argparse.ArgumentParser(description="两项评价的可见文本预算，未发起模型请求")
    parser.add_argument("--tokens", type=int, nargs="+", default=[20000, 30000], help="原文长度")
    parser.add_argument(
        "--baseline", type=int, help="另跑纯 AI 终稿的新增用量，省略则比较复用和等长重跑"
    )
    parser.add_argument("--extraction", type=int, default=0, help="另行抽取证据的输入和输出合计")
    parser.add_argument("--other", type=int, default=0, help="其他新增用量，如重试和封装")
    args = parser.parse_args()
    try:
        counts = text_sizes()
        rows = []
        for total in args.tokens:
            for base in [0, total] if args.baseline is None else [args.baseline]:
                for full in (False, True):
                    row = scenario(
                        counts,
                        total,
                        full=full,
                        baseline=base,
                        extraction=args.extraction,
                        other=args.other,
                    )
                    rows.append({"evidence": "full" if full else "compact", **row})
        print(json.dumps({"encoding": "o200k_base", "parts": counts, "scenarios": rows}, indent=2))
    except ImportError:
        parser.error("请先安装可选的 count 依赖")
    except ValueError as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()
