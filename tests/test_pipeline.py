"""전체 파이프라인 — 이벤트 재생 → 카드·decision.json·trace."""

import json

from agent.replay import RunConfig, run


def _run(tmp_path, profile="data/profiles/profile-a.yaml", run_id="t-a"):
    cfg = RunConfig(
        profile=profile,
        out_root=str(tmp_path / "outputs"),
        traces_dir=str(tmp_path / "traces"),
        run_id=run_id,
        judge="rule",
        draft=False,
    )
    return run(cfg)


def test_pipeline_produces_briefing_and_trace(tmp_path):
    result = _run(tmp_path)
    briefing = result.briefing_path.read_text(encoding="utf-8")
    assert "# 오픈 전 브리핑" in briefing
    assert "## 오늘 처리" in briefing
    assert "notice-1302" in briefing

    decision = json.loads(result.decision_path.read_text(encoding="utf-8"))
    assert decision["summary"]["items"] == 5
    assert decision["summary"]["silenced"] == 4
    assert decision["briefing_time"] == "08:30"

    records = [json.loads(l) for l in result.trace_path.read_text(encoding="utf-8").splitlines()]
    gates = {r["gate"] for r in records}
    assert {"run", "change", "silence", "relevance", "classify"} <= gates

    silence_reasons = [r["reason"] for r in records if r["gate"] == "silence" and r["decided"] == "silence"]
    joined = " ".join(silence_reasons)
    assert "중복" in joined and "다른 지점" in joined and "완료" in joined

    # 모든 판단에 문장 근거가 있어야 합니다
    for rec in records:
        assert rec["reason"].strip()


def test_pipeline_profile_b_has_more_cards(tmp_path):
    a = _run(tmp_path, "data/profiles/profile-a.yaml", "t-a2")
    b = _run(tmp_path, "data/profiles/profile-b.yaml", "t-b2")
    assert a.summary["selected"] == 3
    assert b.summary["selected"] == 5
    a_text = a.briefing_path.read_text(encoding="utf-8")
    b_text = b.briefing_path.read_text(encoding="utf-8")
    assert "> 원문:" not in a_text
    assert "> 원문:" in b_text


def test_pipeline_is_repeatable(tmp_path):
    first = _run(tmp_path, run_id="r1")
    second = _run(tmp_path, run_id="r2")
    d1 = json.loads(first.decision_path.read_text(encoding="utf-8"))
    d2 = json.loads(second.decision_path.read_text(encoding="utf-8"))
    assert [i["doc_id"] for i in d1["items"]] == [i["doc_id"] for i in d2["items"]]
    assert [i["decision"] for i in d1["items"]] == [i["decision"] for i in d2["items"]]
