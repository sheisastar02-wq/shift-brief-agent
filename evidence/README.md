# evidence/ — 제출용 실행 기록 사본

`bash scripts/run_e2e.sh` 를 실행하면 이 폴더에 자동으로 쌓입니다.
모든 데이터는 가상이고, 기록은 실행 시각 기준입니다.

| 파일 | 설명 |
|---|---|
| `e2e-1-briefing.jsonl` | 정상 브리핑 + 초안 승인 (프로필 A) |
| `e2e-2-reject.jsonl` | 승인 거절 → 초안 폐기 (프로필 A) |
| `e2e-3-profile-b.jsonl` | 같은 이벤트·프로필 B(상세) 비교 |
| `e2e-0-rule.jsonl` | 키 없이 돌린 규칙 판단 기준선(오프라인 재현) |
| `SUMMARY.md` | trace 요약표(제출 설명서 부록 A 에 자동 삽입) |
| `baseline/` | 규칙 판단으로 만든 결정적 A/B 비교 기록 |

trace 한 줄 = 한 판단입니다. 뷰어는 `viewer/trace_viewer.html` 에 파일을 끌어다 놓으면 열립니다.
각 실행의 `decision.json` 에는 사용한 모델(`"model"`)이 남습니다.
