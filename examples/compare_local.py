"""Offline comparison with CodeFluent's session labels. Supply the upstream golden set JSON."""

import argparse
import json
from pathlib import Path

from titl_eval.codefluent_core import BEHAVIORS
from titl_eval.gateway import analyze


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("golden_set", type=Path)
    data = json.loads(parser.parse_args().golden_set.read_text(encoding="utf-8"))
    sessions = data["session_scoring"]
    tp = fp = fn = 0
    for session in sessions:
        prompts = [
            {"id": f"u{i}", "role": "user", "content": p}
            for i, p in enumerate(session["prompts"], 1)
        ]
        r = analyze({"id": session["id"], "messages": prompts}, engine="local", budget_tokens=0)
        flags = r["local"]["behavior_message_ids"]
        labels = session["expected"]["fluency_behaviors"]
        if set(labels) != set(BEHAVIORS) or not all(type(v) is bool for v in labels.values()):
            raise ValueError("Unrecognized upstream labels")
        for k in BEHAVIORS:
            hit = bool(flags[k])
            tp += hit and labels[k]
            fp += hit and not labels[k]
            fn += not hit and labels[k]

    def ratio(a, b):
        return round(a / b, 4) if b else None

    print(
        json.dumps(
            {
                "sessions": len(sessions),
                "tp": tp,
                "fp": fp,
                "fn": fn,
                "precision": ratio(tp, tp + fp),
                "recall": ratio(tp, tp + fn),
                "f1": ratio(2 * tp, 2 * tp + fp + fn),
            }
        )
    )


if __name__ == "__main__":
    main()
