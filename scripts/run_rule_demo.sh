#!/usr/bin/env bash
# API 키 없이도 관문·침묵·개인화·결과물 형식을 확인합니다(규칙 판단).
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PY:-python}"
if [ -x .venv/bin/python ]; then PY=".venv/bin/python"; fi

rm -rf outputs/rule-a outputs/rule-b
rm -f traces/rule-a.jsonl traces/rule-b.jsonl

"$PY" -m agent.replay --judge rule --profile data/profiles/profile-a.yaml --approval approve --run-id rule-a
"$PY" -m agent.replay --judge rule --profile data/profiles/profile-b.yaml --approval approve --run-id rule-b
echo
echo "A(간결): outputs/rule-a/briefing.md"
echo "B(상세): outputs/rule-b/briefing.md"
