#!/usr/bin/env python3
"""evidence/SUMMARY.md 를 docs/submission.md 의 E2E 구간에 삽입합니다."""

from __future__ import annotations

from pathlib import Path

DOC = Path("docs/submission.md")
SUMMARY = Path("evidence/SUMMARY.md")
START = "<!-- E2E:START -->"
END = "<!-- E2E:END -->"


def main() -> int:
    if not SUMMARY.is_file():
        print(f"{SUMMARY} 가 없습니다. 먼저 scripts/run_e2e.sh 를 실행하세요.")
        return 1
    text = DOC.read_text(encoding="utf-8")
    if START not in text or END not in text:
        print("submission.md 에 E2E 마커가 없습니다.")
        return 1
    head, rest = text.split(START, 1)
    _, tail = rest.split(END, 1)
    body = (
        SUMMARY.read_text(encoding="utf-8")
        .replace("# 실행 기록 요약", "## 실행 기록 요약(자동 생성)")
        .replace("\n## `", "\n### `")
    )
    DOC.write_text(f"{head}{START}\n\n{body}\n{END}{tail}", encoding="utf-8")
    print("docs/submission.md 갱신 완료")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
