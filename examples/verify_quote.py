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
HOLDOUT = {
    "H01": (44, 60, True, False, 44, 60),
    "H02": (140, 120, True, False, 140, 140),
    "H03": (40, 75, True, True, 75, 40),
    "H04": (55, 78, False, False, 55, 78),
    "H05": (29, 50, True, False, 29, 29),
    "H07": (36, 70, True, False, 36, 70),  # waiver expired
    "H08": (34 + 28, 60, True, False, 62, 62),  # pooled usage
    "H09": (0, 15, True, False, 15, 15),
    "H10": (18, None, False, False, 18, 18),  # no minimum
    "H06": (12, None, False, False, 12, 12),  # negative control: 3 rows of 4 units
}


def validate(data, evals):
    expected_outputs = {row["id"]: row["expected_output"] for row in evals["evals"]}
    if set(expected_outputs) != set(HOLDOUT):
        raise ValueError("Unexpected holdout set")
    for rows, fixtures, fields in [
        (data["tasks"], TASKS, ("ai", "team")),
        (data["asset"]["cases"], HOLDOUT, ("without_skill", "with_skill")),
    ]:
        if {r["id"] for r in rows} != set(fixtures) or len(rows) != len(fixtures):
            raise ValueError("Fixture id mismatch")
        for row in rows:
            cid = row["id"]
            usage, floor, active, waived, control, assisted = fixtures[cid]
            truth = max(usage, floor) if active and not waived else usage
            if cid in HOLDOUT and f"{truth} units" not in expected_outputs[cid]:
                raise ValueError(f"{cid} has an inconsistent target")
            for field, answer in zip(fields, (control, assisted), strict=True):
                observed = row[field]["quality"] if cid in TASKS else row[field]
                if observed != int(answer == truth):
                    raise ValueError(f"{cid} {field} disagrees with the billing rule")


if __name__ == "__main__":
    validate(
        json.loads((BASE / "quote.json").read_text(encoding="utf-8")),
        json.loads(
            (BASE.parent / "skills/quote-review/evals/evals.json").read_text(encoding="utf-8")
        ),
    )
    print("Verified 4 task pairs and 10 holdout pairs from synthetic answers.")
