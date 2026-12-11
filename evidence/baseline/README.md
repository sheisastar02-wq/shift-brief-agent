# evidence/baseline — 오프라인 기준선(LLM 아님)

`bash scripts/run_rule_demo.sh` 로 만든 **규칙 판단기(RuleJudge)** 실행 기록입니다.
Gemini 키 없이도 5단계 관문·침묵·개인화·결과물 형식을 그대로 재현할 수 있게 남겨 둡니다.

- `baseline-a.jsonl` / `baseline-b.jsonl` — trace 30줄 (프로필 A/B)
- `baseline-a-briefing.md` / `baseline-b-briefing.md` — 카드
- `baseline-a-decision.json` / `baseline-b-decision.json` — 판단 상세

두 실행의 차이는 프로필 값 두 개(`briefing_style`, `user.categories`)뿐이고 `history` 는 동일합니다.
A는 카드 3건·인용 없음, B는 카드 5건·원문 인용 포함이며 선케어 인수인계가 '담당 밖'으로 강등됩니다.

> 실제 Deep Agents(Gemini) 실행 기록은 `evidence/e2e-*.jsonl` 에 생성됩니다.
> 이 폴더의 기록은 `judged_by: "rule"` 이며, LLM 판단의 대체물이 아니라 **재현 가능한 기준선**입니다.
