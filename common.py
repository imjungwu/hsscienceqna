"""공통 경로, 환경변수(.env), 로깅, SQLite DB 및 날짜/텍스트 유틸리티."""

from __future__ import annotations

import logging
import os
import re
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "qna.db"
AUTH_DIR = DATA_DIR / "auth"
DEBUG_DIR = DATA_DIR / "debug"
OUTPUT_DIR = ROOT / "output"
LOG_DIR = ROOT / "logs"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS posts(
  id INTEGER PRIMARY KEY,
  site TEXT NOT NULL,
  post_id TEXT NOT NULL,
  url TEXT,
  title TEXT,
  author TEXT,
  author_date TEXT,
  posted_at TEXT,
  lecture_tag TEXT,
  question_text TEXT,
  answer_text TEXT,
  status TEXT NOT NULL DEFAULT 'ok',
  crawled_at TEXT NOT NULL,
  updated_at TEXT,
  UNIQUE(site, post_id)
);

CREATE TABLE IF NOT EXISTS classifications(
  site TEXT NOT NULL,
  post_id TEXT NOT NULL,
  subject TEXT,
  major_unit TEXT,
  sub_unit TEXT,
  core_concept TEXT,
  question_type TEXT,
  confusion_summary TEXT,
  keywords TEXT,
  model TEXT,
  classified_at TEXT,
  source TEXT NOT NULL DEFAULT 'ai',
  PRIMARY KEY(site, post_id),
  FOREIGN KEY(site, post_id) REFERENCES posts(site, post_id)
);

CREATE TABLE IF NOT EXISTS crawl_state(
  site TEXT PRIMARY KEY,
  last_crawled_at TEXT NOT NULL,
  oldest_posted_at TEXT,
  newest_posted_at TEXT,
  newest_post_id TEXT,
  last_page_seen INTEGER,
  total_saved INTEGER DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_posts_site_date ON posts(site, posted_at);
"""


def ensure_dirs() -> None:
    for d in (DATA_DIR, AUTH_DIR, DEBUG_DIR, OUTPUT_DIR, LOG_DIR):
        d.mkdir(parents=True, exist_ok=True)


def load_env(path: Optional[Path] = None) -> None:
    """프로젝트 루트 .env 파일을 읽어 os.environ에 채운다(기존 환경변수 우선)."""
    env_path = path or (ROOT / ".env")
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and ((val[0] == val[-1] == '"') or (val[0] == val[-1] == "'")):
            val = val[1:-1]
        if key:
            os.environ.setdefault(key, val)


def get_logger(name: str, level: int = logging.INFO) -> logging.Logger:
    ensure_dirs()
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger
    logger.setLevel(level)
    logger.propagate = False
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%H:%M:%S")

    sh = logging.StreamHandler()
    sh.setLevel(level)
    sh.setFormatter(fmt)
    logger.addHandler(sh)

    fh = logging.FileHandler(LOG_DIR / f"{name}.log", encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
    logger.addHandler(fh)
    return logger


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(classifications)").fetchall()}
    if "source" not in cols:
        conn.execute("ALTER TABLE classifications ADD COLUMN source TEXT NOT NULL DEFAULT 'ai'")
    conn.commit()


def connect(db_path: Path = DB_PATH) -> sqlite3.Connection:
    ensure_dirs()
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    init_schema(conn)
    return conn


def normalize_text(text: Optional[str]) -> str:
    if not text:
        return ""
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    lines = [line.rstrip() for line in cleaned.split("\n")]
    joined = "\n".join(lines)
    joined = re.sub(r"\n{3,}", "\n\n", joined)
    return joined.strip()


def parse_date(text: Optional[str], now: Optional[datetime] = None) -> Optional[str]:
    """게시판 날짜/상대시간 문자열을 ISO YYYY-MM-DD로 정규화한다."""
    if not text:
        return None
    ref = now or datetime.now()
    today = ref.date()
    s = text.strip()
    if not s:
        return None

    if any(tok in s for tok in ("방금", "초 전", "분 전", "시간 전", "오늘")):
        return today.isoformat()
    if "어제" in s:
        return (today - timedelta(days=1)).isoformat()

    m = re.search(r"(\d+)\s*일\s*전", s)
    if m:
        return (today - timedelta(days=int(m.group(1)))).isoformat()

    # HH:MM 형태(오늘 글)
    if re.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?", s):
        return today.isoformat()

    # YYYY.MM.DD / YYYY-MM-DD / YYYY/MM/DD
    m = re.search(r"(20\d{2})[.\-/](\d{1,2})[.\-/](\d{1,2})", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            return None

    # YY.MM.DD / YY-MM-DD
    m = re.search(r"(?<!\d)(\d{2})[.\-/](\d{1,2})[.\-/](\d{1,2})(?!\d)", s)
    if m:
        try:
            return date(2000 + int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            return None

    # MM.DD / MM-DD / MM/DD (올해 기준, 미래 날짜면 작년으로 보정)
    m = re.search(r"(?<!\d)(\d{1,2})[.\-/](\d{1,2})(?!\d)", s)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
        try:
            candidate = date(today.year, month, day)
            if candidate > today + timedelta(days=2):
                candidate = date(today.year - 1, month, day)
            return candidate.isoformat()
        except ValueError:
            return None

    return None


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")
