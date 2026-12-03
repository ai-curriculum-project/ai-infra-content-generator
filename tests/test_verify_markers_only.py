"""Marker-only verification failures ship as PRs instead of parking.

Regression (2026-12-02): 19 of 20 parked solution items scored 72-93 on the
quality judge (bar 70) and were blocked solely by ``needs-research`` markers.
The self-heal agent has no research step, so two heal runs per item were
wasted before parking. Policy: open the PR; the steward resolves markers on
the branch with the research agent (bounded), then merges.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from aicg import org_runner
from aicg.org_runner import is_markers_only_failure


def _marker(path: str = "a/SOLUTION.md") -> dict:
    return {
        "type": "needs_research_marker",
        "severity": "error",
        "message": f"{path} still contains a `needs-research` marker.",
    }


def _judge(score: int, blockers: list[str], threshold: int = 70) -> dict:
    return {
        "type": "quality_below_threshold",
        "severity": "error",
        "message": f"Quality judge: {score}/100",
        "score": score,
        "threshold": threshold,
        "blockers": blockers,
    }


MARKER_BLOCKER = "Unresolved `needs-research` marker on line 191 requesting a source"


def test_marker_finding_alone_is_markers_only() -> None:
    assert is_markers_only_failure([_marker()])


def test_passing_score_with_only_marker_blockers_is_markers_only() -> None:
    findings = [_marker(), _judge(85, [MARKER_BLOCKER, "Two unresolved <!-- needs-research --> notes"])]
    assert is_markers_only_failure(findings)


def test_warnings_do_not_disqualify() -> None:
    warning = {"type": "file_missing_trailing_newline", "severity": "warning", "message": "x"}
    assert is_markers_only_failure([_marker(), warning])


def test_low_score_is_not_markers_only() -> None:
    assert not is_markers_only_failure([_marker(), _judge(60, [MARKER_BLOCKER])])


def test_non_marker_judge_blocker_is_not_markers_only() -> None:
    findings = [_judge(85, [MARKER_BLOCKER, "Rubric arithmetic errors in 5 of 15 rows"])]
    assert not is_markers_only_failure(findings)


def test_other_error_type_is_not_markers_only() -> None:
    missing = {"type": "missing_required_sections", "severity": "error", "message": "x"}
    assert not is_markers_only_failure([_marker(), missing])


def test_manual_review_marker_still_parks() -> None:
    manual = {"type": "manual_review_marker", "severity": "error", "message": "x"}
    assert not is_markers_only_failure([manual])


def test_judge_blocker_without_score_is_not_markers_only() -> None:
    bad = _judge(0, [MARKER_BLOCKER])
    bad.pop("score")
    assert not is_markers_only_failure([bad])


def test_empty_findings_is_not_markers_only() -> None:
    assert not is_markers_only_failure([])


def _report(findings: list[dict]) -> dict:
    return {
        "status": "incomplete",
        "work_item_count": 1,
        "work_items": [{"findings": [], "actions": [{"path": "a/SOLUTION.md", "findings": findings}]}],
    }


@pytest.fixture
def stub_verify(monkeypatch: pytest.MonkeyPatch):
    calls = {"verify": 0, "heal": 0}

    def install(findings: list[dict]) -> dict:
        def fake_verify(*_a, **_k):
            calls["verify"] += 1
            return _report(findings)

        def fake_heal(**_k):
            calls["heal"] += 1
            return {"status": "ok"}

        monkeypatch.setattr("aicg.verify.verify_repo", fake_verify)
        monkeypatch.setattr(org_runner, "_invoke_verify_self_heal_agent", fake_heal)
        monkeypatch.setattr(
            "aicg.judge.JudgeConfig.from_manifest",
            classmethod(lambda cls, m: SimpleNamespace(enabled=False)),
        )
        return calls

    return install


def test_self_heal_short_circuits_on_markers_only(stub_verify) -> None:
    calls = stub_verify([_marker(), _judge(88, [MARKER_BLOCKER])])
    out = org_runner._verify_with_self_heal(
        manifest=SimpleNamespace(), workspace=Path("."), repo_path=Path("."),
        item={"repo": "r", "work_id": "w"}, plan={},
    )
    assert out["status"] == "verified_with_markers"
    assert calls["heal"] == 0  # no wasted self-heal runs
    assert calls["verify"] == 1


def test_self_heal_still_runs_for_real_defects(stub_verify) -> None:
    calls = stub_verify([_judge(85, ["Rubric arithmetic errors"])])
    out = org_runner._verify_with_self_heal(
        manifest=SimpleNamespace(), workspace=Path("."), repo_path=Path("."),
        item={"repo": "r", "work_id": "w"}, plan={},
    )
    assert out["status"] == "verification_failed"
    assert calls["heal"] == org_runner.VERIFY_SELF_HEAL_MAX_ATTEMPTS - 1
