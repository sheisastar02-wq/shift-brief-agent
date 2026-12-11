#!/usr/bin/env bash
# 데모 3장면을 한 번에 만듭니다. (실제 Gemini 호출 · GEMINI_API_KEY 필요)
#   1) 정상 브리핑 + 초안 승인
#   2) 승인 거절 → 초안 폐기
#   3) 프로필 B(상세) — 같은 이벤트, 다른 결과
set -euo pipefail
cd "$(dirname "$0")/.."

PY="${PY:-python}"
if [ -x .venv/bin/python ]; then PY=".venv/bin/python"; fi

if [ -z "${GEMINI_API_KEY:-}${GOOGLE_API_KEY:-}" ] && [ ! -f .env ]; then
  echo "GEMINI_API_KEY 가 없습니다. .env 또는 환경변수로 설정하세요." >&2
  exit 1
fi

rm -rf outputs/demo-1-briefing outputs/demo-2-reject outputs/demo-3-profile-b
rm -f traces/demo-1-briefing.jsonl traces/demo-2-reject.jsonl traces/demo-3-profile-b.jsonl

echo "== 1) 정상 브리핑 (프로필 A, 승인) =="
"$PY" -m agent.replay --judge llm --profile data/profiles/profile-a.yaml \
  --approval approve --run-id demo-1-briefing

echo "== 2) 승인 거절 (프로필 A, 거절) =="
"$PY" -m agent.replay --judge llm --profile data/profiles/profile-a.yaml \
  --approval reject --run-id demo-2-reject \
  --reject-reason "점장님이 어제 이미 단톡에 공지하셨음 — 중복 게시하지 않음"

echo "== 3) 프로필 B 상세 모드 (같은 이벤트) =="
"$PY" -m agent.replay --judge llm --profile data/profiles/profile-b.yaml \
  --approval approve --run-id demo-3-profile-b

echo
echo "결과물: outputs/demo-*/briefing.md, outputs/demo-*/decision.json, traces/demo-*.jsonl"
echo "뷰어:   viewer/trace_viewer.html 를 열고 traces/demo-1-briefing.jsonl 을 끌어다 놓으세요."
