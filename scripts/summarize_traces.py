#!/usr/bin/env python3
"""실행 기록(JSONL)을 제출용 표로 요약합니다.

    python scripts/summarize_traces.py --dir evidence --out evidence/SUMMARY.md
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def summarize(paths: list[Path]) -> str:
    out: list[str] = ["# 실행 기록 요약", ""]
    for path in paths:
        rows = load(path)
        gates = Counter(r.get("gate") for r in rows)
        decided = Counter(r.get("decided") for r in rows)
        out.append(f"## `{path.name}` — {len(rows)}줄")
        out.append("")
        out.append("- 단계: " + ", ".join(f"{k} {v}" for k, v in sorted(gates.items())))
        out.append("- 판단: " + ", ".join(f"{k} {v}" for k, v in sorted(decided.items())))
        items = [r for r in rows if r.get("gate") == "relevance"]
        out.append("")
        if items:
            out.append("| 이벤트 | 판단 | 근거 | 사유 |")
            out.append("|---|---|---|---|")
            for r in items:
                ev = ", ".join(r.get("evidence") or []) or "-"
                reason = (r.get("reason") or "").replace("|", "/")
                out.append(f"| {r.get('event_id')} | {r.get('decided')} | {ev} | {reason} |")
            out.append("")
        silences = [r for r in rows if r.get("gate") == "silence" and r.get("decided") == "silence"]
        if silences:
            out.append("**침묵 기록**")
            for r in silences:
                out.append(f"- `{r.get('event_id')}` — {r.get('reason')}")
            out.append("")
        approvals = [r for r in rows if r.get("gate") == "approval" and r.get("decided") != "skipped"]
        if approvals:
            out.append("**승인 관문**")
            for r in approvals:
                ext = r.get("external_action") or {}
                out.append(f"- `{r.get('decided')}` — {r.get('reason')} ({ext.get('approval') or ext.get('type') or '-'})")
            out.append("")
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", default="evidence")
    parser.add_argument("--out", default="evidence/SUMMARY.md")
    args = parser.parse_args()

    d = Path(args.dir)
    paths = sorted(d.glob("*.jsonl"))
    if not paths:
        print(f"JSONL 없음: {d}")
        return 1
    text = summarize(paths)
    Path(args.out).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
