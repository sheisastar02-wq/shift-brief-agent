.PHONY: help install test rule demo e2e clean

help:
	@echo "make install  — venv + 의존성 설치"
	@echo "make test     — 테스트(키 불필요)"
	@echo "make rule     — 규칙 판단으로 결과물 확인(키 불필요)"
	@echo "make demo     — 실제 Gemini 3장면(정상/거절/프로필 B)"
	@echo "make e2e      — 제출용 실행 기록 5종 + evidence/"

install:
	python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt -r requirements-dev.txt

test:
	. .venv/bin/activate && python -m pytest -q

rule:
	bash scripts/run_rule_demo.sh

demo:
	bash scripts/run_demo.sh

e2e:
	bash scripts/run_e2e.sh

clean:
	rm -rf outputs/* traces/*.jsonl .pytest_cache **/__pycache__
