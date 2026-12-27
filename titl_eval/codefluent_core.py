"""Selected scoring logic from https://github.com/frederick-douglas-pearce/codefluent/tree/3bf1bba6ceb730361d0c0dd1bbdf454edfeaba67

webapp/{main,task_classification}.py and codefluent-v2.1.md (shared/prompts/scoring/v2.1.md).
Local changes: extracted scoring routines and formatting only.

MIT License

Copyright (c) 2026 Fred Pearce

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

TASK_TYPES: list[str] = [
    "feature",
    "bug_fix",
    "refactor",
    "debug",
    "test",
    "docs",
    "chore",
    "exploration",
]
BEHAVIORS = [
    "iteration_and_refinement",
    "clarifying_goals",
    "specifying_format",
    "providing_examples",
    "setting_interaction_terms",
    "checking_facts",
    "questioning_reasoning",
    "identifying_missing_context",
    "adjusting_approach",
    "building_on_responses",
    "providing_feedback",
]


CONFIG_ELIGIBLE_BEHAVIORS = {
    "setting_interaction_terms",
    "identifying_missing_context",
    "questioning_reasoning",
}


VALID_CODING_PATTERNS = [
    "conceptual_inquiry",
    "generation_then_comprehension",
    "hybrid_code_explanation",
    "ai_delegation",
    "progressive_ai_reliance",
    "iterative_ai_debugging",
]


HIGH_QUALITY_PATTERNS = [
    "conceptual_inquiry",
    "generation_then_comprehension",
    "hybrid_code_explanation",
]


LOW_QUALITY_PATTERNS = [
    "ai_delegation",
    "progressive_ai_reliance",
    "iterative_ai_debugging",
]


def _derive_pattern_quality(pattern: str) -> str:
    if pattern in HIGH_QUALITY_PATTERNS:
        return "high"
    if pattern in LOW_QUALITY_PATTERNS:
        return "low"
    return "unknown"


def validate_score_result(raw, session_id: str, prompt_count: int) -> dict:
    """Validate and sanitize a scoring API response."""
    if not isinstance(raw, dict):
        return {"session_id": session_id, "error": "API response is not a valid object"}

    raw_behaviors = raw.get("fluency_behaviors", {})
    if not isinstance(raw_behaviors, dict):
        raw_behaviors = {}
    fluency_behaviors = {
        b: raw_behaviors.get(b, False) if isinstance(raw_behaviors.get(b), bool) else False
        for b in BEHAVIORS
    }

    overall_score = 0
    raw_score = raw.get("overall_score")
    if isinstance(raw_score, (int, float)) and not isinstance(raw_score, bool):
        overall_score = round(min(100, max(0, raw_score)))

    raw_pattern = raw.get("coding_pattern", "")
    coding_pattern = (
        raw_pattern
        if isinstance(raw_pattern, str) and raw_pattern in VALID_CODING_PATTERNS
        else "unknown"
    )

    coding_pattern_quality = _derive_pattern_quality(coding_pattern)

    one_line_summary = ""
    raw_summary = raw.get("one_line_summary")
    if isinstance(raw_summary, str):
        one_line_summary = raw_summary[:200]

    # task_type: must be in TASK_TYPES
    raw_task_type = raw.get("task_type")
    task_type = (
        raw_task_type if isinstance(raw_task_type, str) and raw_task_type in TASK_TYPES else None
    )

    # task_type_confidence: clamp 0-1
    task_type_confidence = None
    raw_confidence = raw.get("task_type_confidence")
    if isinstance(raw_confidence, (int, float)) and not isinstance(raw_confidence, bool):
        task_type_confidence = min(1.0, max(0.0, float(raw_confidence)))

    all_behaviors_true = all(v is True for v in fluency_behaviors.values())
    suspicious_perfect_score = overall_score == 100 and all_behaviors_true

    result = {
        "session_id": session_id,
        "fluency_behaviors": fluency_behaviors,
        "overall_score": overall_score,
        "coding_pattern": coding_pattern,
        "coding_pattern_quality": coding_pattern_quality,
        "one_line_summary": one_line_summary,
        "low_confidence": prompt_count < 3,
        "suspicious_perfect_score": suspicious_perfect_score,
    }
    if task_type is not None:
        result["task_type"] = task_type
    if task_type_confidence is not None:
        result["task_type_confidence"] = task_type_confidence
    return result


def compute_aggregate(scored_sessions: list, config_behaviors: dict = None) -> dict:
    """Compute aggregate fluency metrics across scored sessions."""
    n = len(scored_sessions)
    total_behaviors = len(BEHAVIORS)
    prevalence = {}
    cfg = config_behaviors or {}

    # Compute per-session effective scores based on behavior counts (session OR config)
    # Attach effective_score to each session so the frontend can display it directly
    score_sum = 0
    for s in scored_sessions:
        effective_count = sum(
            1
            for b in BEHAVIORS
            if s.get("fluency_behaviors", {}).get(b, False)
            or (b in CONFIG_ELIGIBLE_BEHAVIORS and cfg.get(b, False))
        )
        effective_score = round((effective_count / total_behaviors) * 100)
        s["effective_score"] = effective_score
        score_sum += effective_score

    for b in BEHAVIORS:
        count = sum(
            1
            for s in scored_sessions
            if s.get("fluency_behaviors", {}).get(b, False)
            or (b in CONFIG_ELIGIBLE_BEHAVIORS and cfg.get(b, False))
        )
        prevalence[b] = round(count / n, 2) if n else 0

    patterns = {}
    for s in scored_sessions:
        p = s.get("coding_pattern", "unknown")
        patterns[p] = patterns.get(p, 0) + 1

    avg_score = round(score_sum / n) if n else 0

    result = {
        "conversations_scored": n,
        "sessions_scored": n,  # deprecated alias
        "average_score": avg_score,
        "behavior_prevalence": prevalence,
        "pattern_distribution": patterns,
    }

    if config_behaviors:
        result["config_behaviors"] = config_behaviors

    return result
