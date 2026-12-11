#!/usr/bin/env bash
# 실제 Gemini E2E — 제출용 실행 기록 5종을 만들고 evidence/ 로 복사합니다.
#   (1) 정상 브리핑+승인 (2) 승인 거절 (3) 프로필 B 비교 + 규칙 모드 기준선
#
# 사용:  bash scripts/run_e2e.sh
# 필요:  GEMINI_API_KEY (환경변수 또는 .env)
set -euo pipefail
cd "$(dirname "$0")/.."

PY="${PY:-python}"
if [ -x .venv/bin/python ]; then PY=".venv/bin/python"; fi

if [ -z "${GEMINI_API_KEY:-}${GOOGLE_API_KEY:-}" ] && [ ! -f .env ]; then
  echo "GEMINI_API_KEY 가 없습니다." >&2
  exit 2
fi

mkdir -p evidence
rm -rf outputs/e2e-1-briefing outputs/e2e-2-reject outputs/e2e-3-profile-b outputs/e2e-0-rule
rm -f traces/e2e-*.jsonl evidence/*.jsonl evidence/*.md evidence/*.json

echo "== [0/3] 기준선: 규칙 판단(키 불필요) =="
"$PY" -m agent.replay --judge rule --approval approve --profile data/profiles/profile-a.yaml \
  --run-id e2e-0-rule

echo "== [1/3] 정상 브리핑 + 초안 승인 =="
"$PY" -m agent.replay --judge llm --approval approve --profile data/profiles/profile-a.yaml \
  --run-id e2e-1-briefing

sleep 10
echo "== [2/3] 승인 거절 → 초안 폐기 =="
"$PY" -m agent.replay --judge llm --approval reject --profile data/profiles/profile-a.yaml \
  --run-id e2e-2-reject \
  --reject-reason "점장님이 어제 이미 단톡에 공지하셨음 — 중복 게시하지 않음"

sleep 10
echo "== [3/3] 프로필 B(상세) — 같은 이벤트, 다른 결과 =="
"$PY" -m agent.replay --judge llm --approval approve --profile data/profiles/profile-b.yaml \
  --run-id e2e-3-profile-b

echo "== 증빙 복사 =="
cp traces/e2e-*.jsonl evidence/
for d in outputs/e2e-*; do
  name="$(basename "$d")"
  cp "$d/briefing.md" "evidence/${name}-briefing.md"
  cp "$d/decision.json" "evidence/${name}-decision.json"
done

"$PY" scripts/summarize_traces.py --dir evidence --out evidence/SUMMARY.md
"$PY" scripts/fill_submission.py
echo
echo "완료. evidence/SUMMARY.md 를 확인하세요."
