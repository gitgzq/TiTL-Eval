"""Re-grade the hand-authored outputs independently, without running an agent."""

import json
from pathlib import Path

BASE = Path(__file__).resolve().parent
# (usage, minimum, active, waived, control answer, assisted answer)
TASKS = {
    "Q01": (80, 100, True, False, 80, 100),
    "Q02": (80, 100, True, True, 80, 80),
    "Q03": (70, 100, False, False, 70, 100),
    "Q04": (65, 90, True, False, 65, 90),
}


def validate(data):
    rows = data["tasks"]
    if {r["id"] for r in rows} != set(TASKS) or len(rows) != len(TASKS):
        raise ValueError("Fixture id mismatch")
    for row in rows:
        cid = row["id"]
        usage, floor, active, waived, control, assisted = TASKS[cid]
        truth = max(usage, floor) if active and not waived else usage
        for field, answer in zip(("ai", "team"), (control, assisted), strict=True):
            if row[field]["quality"] != int(answer == truth):
                raise ValueError(f"{cid} {field} disagrees with the billing rule")


if __name__ == "__main__":
    validate(json.loads((BASE / "quote.json").read_text(encoding="utf-8")))
    print("Verified 4 task pairs from synthetic answers.")
