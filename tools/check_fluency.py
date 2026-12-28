"""Optional parity check against a local, pinned upstream checkout and its synthetic logs."""

import hashlib
import sys
from pathlib import Path
from unittest.mock import patch

from vendor_fluency import PIN, SHA256


def main(root):
    expected = {
        "insight.py": SHA256,
        "tests/test_level_audit.py": "cb5f573ea527f08981337e854fabe4f16b94836b7b7c5790ee360539491eb088",
        "tests/test_v2_engine.py": "7fdb126fb5ad9e98c86a4ae55d64a777ffb6c128e17256da75f71359e9b71220",
    }
    for name, digest in expected.items():
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Use upstream {PIN}, with original LF line endings")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from titl_eval.fluency import claude_report

    sys.path[:0] = [str(root), str(root / "tests")]
    import insight
    from test_level_audit import profile

    class Compare:
        """Use upstream's fixture builder before it removes the temporary transcripts."""

        ClaudeCodeAdapter = insight.ClaudeCodeAdapter

        @staticmethod
        def parse(paths, adapter):
            return insight.parse(paths, adapter), Path(paths[0]).parent

        @staticmethod
        def build_report_data_v2(parsed):
            corpus, folder = parsed
            reference = insight.build_report_data_v2(corpus)
            actual = claude_report(folder)
            if reference["habits"] != actual["habits"]:
                raise AssertionError("Habit statistics diverged")
            eligible = sum(h["enough"] for h in reference["habits"].values())
            expected_level = reference["level"] if eligible >= 2 else None
            if expected_level != actual["level"]:
                raise AssertionError("Level or evidence qualification diverged")
            return expected_level["value"] if expected_level else None

    cases = [
        dict(checked=0, briefs=0, corrections=0),
        dict(checked=10),
        dict(checked=11, briefs=6, exact=12),
        dict(ship=True),
        dict(ship=True, delegate=True),
        dict(questions=60),
        dict(corrections=0),
        dict(corrections=19),
        dict(failed=20),
        dict(tasks=25, checked=20, missing=5),
        dict(tasks=26, checked=20, missing=6),
        dict(language="es"),
        dict(tasks=1),
    ]
    with (
        patch("socket.socket", side_effect=AssertionError),
        patch("subprocess.Popen", side_effect=AssertionError),
    ):
        levels = [profile(Compare(), **case) for case in cases]
    if set(levels) != {1, 2, 3, 4, 5, None}:
        raise AssertionError("Expected all five levels and an ungraded case")
    print(f"Matched {len(cases)} synthetic profiles across all eight habits and levels 1–5.")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
