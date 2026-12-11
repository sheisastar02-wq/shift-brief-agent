import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

NOW = datetime.fromisoformat("2026-12-11T08:30:00+09:00")


@pytest.fixture(scope="session", autouse=True)
def _chdir_root():
    """데이터 경로(data/...)를 상대경로로 쓰기 위해 프로젝트 루트에서 실행합니다."""
    import os

    old = os.getcwd()
    os.chdir(ROOT)
    yield
    os.chdir(old)


@pytest.fixture()
def store():
    from agent.store import Store

    return Store("data/store")


@pytest.fixture()
def profile_a():
    from agent.store import load_profile

    return load_profile("data/profiles/profile-a.yaml")


@pytest.fixture()
def profile_b():
    from agent.store import load_profile

    return load_profile("data/profiles/profile-b.yaml")


@pytest.fixture()
def events(store):
    return {e.event_id: e for e in store.load_events("data/events/2026-12-11")}
