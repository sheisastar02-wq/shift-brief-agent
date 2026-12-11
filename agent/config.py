"""설정·비밀값 로딩.

비밀값 규칙(대회 규칙 + 개인정보 보호):
- API 키는 환경변수(`GEMINI_API_KEY`, 대안 `GOOGLE_API_KEY`)로만 읽습니다.
- 값을 print/로그/trace/파일에 남기지 않습니다. `.env` 는 .gitignore 대상입니다.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MODEL = "gemini-3.5-flash"
KEY_ENV_NAMES = ("GEMINI_API_KEY", "GOOGLE_API_KEY")


def load_dotenv(path: str | Path = ".env") -> None:
    """아주 작은 .env 로더. 이미 있는 환경변수는 덮어쓰지 않습니다."""
    p = Path(path)
    if not p.is_file():
        return
    for raw in p.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and value and not os.environ.get(key):
            os.environ[key] = value


def api_key() -> str | None:
    """키 값 자체는 절대 반환값을 로그에 남기지 않습니다."""
    for name in KEY_ENV_NAMES:
        value = os.environ.get(name)
        if value:
            return value
    return None


def has_api_key() -> bool:
    return api_key() is not None


def model_name() -> str:
    return os.environ.get("SHIFT_BRIEF_MODEL", DEFAULT_MODEL)


@dataclass(frozen=True)
class Paths:
    """실행에 쓰는 경로 묶음."""

    root: Path = Path(".")
    store_dir: Path = Path("data/store")
    events_dir: Path = Path("data/events/2026-12-11")
    profile: Path = Path("data/profiles/profile-a.yaml")
    outputs_dir: Path = Path("outputs")
    traces_dir: Path = Path("traces")
