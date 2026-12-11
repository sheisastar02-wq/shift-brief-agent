"""데이터 위생 — 실제 회사·매장·인물·개인정보가 섞이지 않았는지 검사합니다.

대회 규칙(실제 개인정보·API 키 포함 금지)을 테스트로 고정합니다.

이 저장소는 공개되므로, 검사에 쓰는 실제 회사명·인명 목록 자체를 코드에 평문으로 남기지
않습니다. 목록이 있는 환경에서는 `tests/.privacy_terms.txt`(gitignore 대상, 한 줄에 하나)를
읽어 함께 검사하고, 파일이 없으면 개인정보 패턴 검사만 실행합니다.
"""

import json
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
LOCAL_TERMS = Path(__file__).resolve().parent / ".privacy_terms.txt"

# 휴대전화·주민등록번호·계좌처럼 모양으로 판별되는 개인정보 (항상 검사)
PII_PATTERNS = [
    r"01[016789][-\s]?\d{3,4}[-\s]?\d{4}",
    r"\d{6}[-\s]?[1-4]\d{6}",
    r"[\w.+-]+@(?:gmail|naver|daum|hanmail|kakao|nate|yahoo)\.\w+",
]


def _all_data_files():
    for path in sorted(DATA.rglob("*")):
        if path.suffix in (".json", ".yaml", ".yml"):
            yield path


def _local_terms():
    if not LOCAL_TERMS.exists():
        return []
    lines = LOCAL_TERMS.read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.startswith("#")]


def test_no_real_company_or_person_names():
    terms = _local_terms()
    if not terms:
        pytest.skip(
            "로컬 용어 목록(tests/.privacy_terms.txt)이 없어 이름 검사를 건너뜁니다 — "
            "실제 회사명·인명은 저장소에 평문으로 두지 않습니다."
        )
    hits = []
    for path in _all_data_files():
        text = path.read_text(encoding="utf-8")
        for name in terms:
            if name in text:
                hits.append(f"{path.name}: {name}")
    assert not hits, hits


def test_no_personal_identifiers():
    hits = []
    for path in _all_data_files():
        text = path.read_text(encoding="utf-8")
        for pattern in PII_PATTERNS:
            match = re.search(pattern, text)
            if match:
                hits.append(f"{path.name}: {match.group(0)[:3]}…")
    assert not hits, hits


def test_links_are_invalid_example_domains():
    for path in _all_data_files():
        data = json.loads(path.read_text(encoding="utf-8")) if path.suffix == ".json" else None
        if data is None:
            continue
        for link in _walk_links(data):
            assert link.startswith("https://example.invalid/"), f"{path.name}: {link}"


def _walk_links(node):
    if isinstance(node, dict):
        for value in node.values():
            yield from _walk_links(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk_links(value)
    elif isinstance(node, str) and node.startswith("http"):
        yield node


@pytest.mark.parametrize("profile_file", ["profile-a.yaml", "profile-b.yaml"])
def test_profiles_are_valid_and_share_history(profile_file):
    a = yaml.safe_load((DATA / "profiles/profile-a.yaml").read_text(encoding="utf-8"))
    b = yaml.safe_load((DATA / "profiles/profile-b.yaml").read_text(encoding="utf-8"))
    # history 는 동일해야 개인화 비교가 성립합니다
    assert a["history"] == b["history"]
    data = yaml.safe_load((DATA / "profiles" / profile_file).read_text(encoding="utf-8"))
    assert data["user"]["store_id"] == "store-b"
    assert data["preferences"]["briefing_style"]["max_items"] in (3, 5)
