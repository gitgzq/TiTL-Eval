"""Command-line entry point. No live agent execution or writes by default."""

import argparse
import json
from pathlib import Path

from .evaluate import AXES, DIMENSIONS, evaluate, weighted_index
from .models import Review, profiles, read_json


def fmt(value, factor=1, unit="", signed=False):
    if value is None:
        return "未测"
    amount = value * factor
    sign = "+" if signed and amount > 0 else ""
    return sign + f"{amount:.2f}".rstrip("0").rstrip(".") + unit


def delta(value):
    return fmt(value, 100, " pp", True)


def render(result, table):
    from jinja2 import Environment, FileSystemLoader, StrictUndefined

    env = Environment(
        loader=FileSystemLoader(Path(__file__).parent), autoescape=True, undefined=StrictUndefined
    )
    env.filters.update(fmt=fmt, delta=delta)
    scores = {
        key: weighted_index(result["marginal"], result["fluency"], p.weights)[1]
        if result["trial"]["enabled"]
        else None
        for key, p in table.items()
    }
    return env.get_template("report.html").render(
        r=result,
        p=result["profile"],
        m=result["marginal"],
        f=result["fluency"],
        trial=result["trial"],
        profiles=table,
        scores=scores,
        dimensions=DIMENSIONS,
        axes=AXES,
    )


def summary(result):
    p, m, f, t = (result[i] for i in ("profile", "marginal", "fluency", "trial"))
    tag = "模拟数据" if result["synthetic"] else "待复核"
    lines = [
        f"TiTL Eval · {tag} · {p['label']} · {' / '.join(str(w) for w in p['weights'])}",
        f"当次边际贡献   {delta(m['delta'])}   可比 {m['paired']}/{m['total']}   胜/平/负 {m['win_tie_loss']}",
        f"AI 驾驭能力   {fmt(f['mean_level'])} / 4   "
        + "  ".join(f"{DIMENSIONS[d]} {row['tasks']} 次" for d, row in f["dimensions"].items()),
    ]
    lines.extend(f"  {x['id']} · {x['exclusion']}" for x in m["cases"] if x["exclusion"])
    if f["insufficient"]:
        lines.append("  证据不足 · " + "、".join(f["insufficient"]))
    if usage := result["evaluation_usage"]:
        lines.append(
            f"评价新增 token   {usage['extra_tokens']} / 原文 {usage['original_tokens']} "
            f"({usage['overhead_pct']:.2f}%) · {usage['source']}"
        )
    else:
        lines.append("评价新增 token   未记录")
    if t["enabled"]:
        lines.append("加权试算       " + fmt(t["index"]) + "   " + "、".join(t["blockers"]))
    return "\n".join(lines)


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def main():
    parser = argparse.ArgumentParser(description="TiTL Eval · 本地计算两项证据，不调用模型")
    parser.add_argument("input", type=Path, nargs="?", help="一批经授权的去标识记录")
    parser.add_argument("--profiles", action="store_true", help="列出业务及两个权重")
    parser.add_argument("--profile", help="替换本次试算的岗位")
    parser.add_argument("--config", type=Path, help="自定义业务表 JSON")
    parser.add_argument("--weighted", action="store_true", help="显示项目自定义加权试算")
    parser.add_argument("--json", action="store_true", help="标准输出改为 JSON")
    parser.add_argument("--html", type=Path, help="另存独立离线 HTML 报告")
    args = parser.parse_args()
    try:
        table = profiles(args.config)
        if args.profiles:
            for slug, p in table.items():
                print(f"{slug:14s} {p.label}   {' / '.join(map(str, p.weights))}   {p.reason}")
            return
        if not args.input:
            parser.error("请指定输入，或用 --profiles 查看业务权重")
        data = read_json(args.input)
        if args.profile:
            data["profile"] = args.profile
        review = Review.model_validate(data)
        result = evaluate(review, table, weighted=args.weighted)
        if args.html:
            body = render(result, table)
            args.html.parent.mkdir(parents=True, exist_ok=True)
            with args.html.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(body)
        print(dump(result).rstrip() if args.json else summary(result))
    except (OSError, ValueError) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()
