"""Command-line entry point. No live agent execution or writes by default."""

import argparse
import json
from pathlib import Path

from .evaluate import AXES, DIMENSIONS, evaluate, weighted_index
from .models import Review, profiles, read_json
from .nvidia import contract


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
        key: weighted_index(result["marginal"], result["fluency"], result["knowledge"], p.weights)[
            1
        ]
        if result["trial"]["enabled"]
        else None
        for key, p in table.items()
    }
    return env.get_template("report.html").render(
        r=result,
        p=result["profile"],
        m=result["marginal"],
        f=result["fluency"],
        k=result["knowledge"],
        trial=result["trial"],
        profiles=table,
        scores=scores,
        dimensions=DIMENSIONS,
        axes=AXES,
    )


def summary(result):
    p, m, f, k, t = (result[i] for i in ("profile", "marginal", "fluency", "knowledge", "trial"))
    tag = "模拟数据" if result["synthetic"] else "待复核"
    lift = fmt(k["delta"], signed=True) if k["mode"] == "native_tier3" else delta(k["delta"])
    lines = [
        f"TiTL Eval · {tag} · {p['label']} · {' / '.join(str(w) for w in p['weights'])}",
        f"当次边际贡献   {delta(m['delta'])}   可比 {m['paired']}/{m['total']}   胜/平/负 {m['win_tie_loss']}",
        f"AI 驾驭能力   {fmt(f['mean_level'])} / 4   "
        + "  ".join(f"{DIMENSIONS[d]} {row['tasks']} 次" for d, row in f["dimensions"].items()),
        f"知识资产       {lift}   {k['mode']}",
    ]
    lines.extend(f"  {x['id']} · {x['exclusion']}" for x in m["cases"] if x["exclusion"])
    if f["insufficient"]:
        lines.append("  证据不足 · " + "、".join(f["insufficient"]))
    lines.extend("  " + reason for reason in k["reasons"])
    if "activated" in k:
        lines.append(
            f"  正例触发 {k['activated']}/{k['positives']}   计划案例 {k['planned_cases']}"
        )
    if k.get("regressions"):
        lines.append("  退化案例 · " + "、".join(k["regressions"]))
    if ci := k.get("uncertainty"):
        lines.append(
            f"  95% 配对区间 [{delta(ci['ci_low'])}, {delta(ci['ci_high'])}]   精度 {ci['precision']}"
        )
    if reuse := k.get("reuse"):
        lines.append(
            f"  后续净节时 {fmt(reuse['net_minutes'], unit=' 分钟')}   额外费用 {reuse['extra_usd'] if reuse['extra_usd'] is not None else '未测'} USD"
        )
    if t["enabled"]:
        lines.append("加权试算       " + fmt(t["index"]) + "   " + "、".join(t["blockers"]))
    return "\n".join(lines)


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def main():
    parser = argparse.ArgumentParser(description="TiTL Eval · 本地计算三项证据，不调用模型")
    parser.add_argument("input", type=Path, nargs="?", help="一批经授权的去标识记录")
    parser.add_argument("--profiles", action="store_true", help="列出业务及三个权重")
    parser.add_argument("--profile", help="替换本次试算的岗位")
    parser.add_argument("--config", type=Path, help="自定义业务表 JSON")
    parser.add_argument("--weighted", action="store_true", help="显示项目自定义加权试算")
    parser.add_argument("--json", action="store_true", help="标准输出改为 JSON")
    parser.add_argument("--html", type=Path, help="另存独立离线 HTML 报告")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--tier3", type=Path, help="读取 SkillEvaluator 运行级 result.json")
    group.add_argument("--export-nvidia", type=Path, help="另存 NVIDIA import-metrics 输入")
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
        result = evaluate(review, table, weighted=args.weighted, live_result=args.tier3)
        outputs = []
        if args.html:
            outputs.append((args.html, render(result, table)))
        if args.export_nvidia:
            outputs.append((args.export_nvidia, dump(contract(review))))
        destinations = {path.resolve() for path, _ in outputs}
        if len(destinations) != len(outputs) or any(path.exists() for path in destinations):
            raise ValueError("请为每项输出选择不同的新文件名")
        for path, body in outputs:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(body)
        print(dump(result).rstrip() if args.json else summary(result))
    except (OSError, ValueError) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()
