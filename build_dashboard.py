"""SQLite 데이터를 집계·직렬화해 단일 HTML 대시보드(output/dashboard.html)를 생성한다."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List

from common import OUTPUT_DIR, ROOT, connect, ensure_dirs, get_logger, now_iso
from curriculum import QUESTION_TYPES, curriculum_order_payload

log = get_logger("build_dashboard")
TEMPLATE_PATH = ROOT / "templates" / "dashboard_template.html"
OUT_PATH = OUTPUT_DIR / "dashboard.html"
DOCS_DIR = ROOT / "docs"
DOCS_OUT_PATH = DOCS_DIR / "index.html"

SITE_LABELS = {
    "megastudy": "메가스터디 J&B",
    "megastudy_bgb": "메가스터디 배기범",
}


def load_records() -> List[Dict[str, Any]]:
    conn = connect()
    try:
        rows = conn.execute(
            """
            SELECT
                p.site, p.post_id, p.url, p.title, p.posted_at, p.lecture_tag,
                p.question_text, p.answer_text,
                c.subject, c.major_unit, c.sub_unit, c.core_concept,
                c.question_type, c.confusion_summary, c.keywords
            FROM posts p
            INNER JOIN classifications c
              ON c.site = p.site AND c.post_id = p.post_id
            WHERE p.status = 'ok'
              AND p.site IN ('megastudy', 'megastudy_bgb')
              AND COALESCE(TRIM(p.question_text), '') <> ''
              AND COALESCE(TRIM(p.answer_text), '') <> ''
              AND c.subject IN ('통합과학1', '통합과학2')
              AND COALESCE(c.major_unit, '') <> '기타/미분류'
              AND COALESCE(c.sub_unit, '') <> '기타/미분류'
              AND COALESCE(c.question_type, '') <> '단순 강의·교재 문의/기타'
            ORDER BY p.posted_at DESC, p.id DESC
            """
        ).fetchall()
    finally:
        conn.close()

    records: List[Dict[str, Any]] = []
    for r in rows:
        kws: List[str] = []
        if r["keywords"]:
            try:
                parsed_kw = json.loads(r["keywords"])
                if isinstance(parsed_kw, list):
                    kws = [str(k) for k in parsed_kw]
            except json.JSONDecodeError:
                kws = []

        subj = r["subject"] or "미분류"
        major = r["major_unit"] or "미분류"
        sub = r["sub_unit"] or "미분류"

        records.append(
            {
                "site": r["site"],
                "post_id": r["post_id"],
                "url": r["url"] or "",
                "title": r["title"] or "",
                "posted_at": r["posted_at"] or "",
                "lecture_tag": r["lecture_tag"] or "",
                "q": r["question_text"] or "",
                "a": r["answer_text"] or "",
                "subject": subj,
                "major": major,
                "sub": sub,
                "concept": r["core_concept"] or "",
                "qtype": r["question_type"] or "",
                "summary": r["confusion_summary"] or "",
                "keywords": kws,
            }
        )
    return records


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.stem}_",
            suffix=".tmp",
            delete=False,
        ) as tf:
            tf.write(content)
            tmp_path = Path(tf.name)
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def build() -> Path:
    ensure_dirs()
    records = load_records()
    classified_cnt = sum(1 for r in records if r["subject"] != "미분류")

    payload = {
        "meta": {
            "generated_at": now_iso(),
            "total": len(records),
            "classified": classified_cnt,
            "site_labels": SITE_LABELS,
            "curriculum": [c for c in curriculum_order_payload() if c.get("major_unit") != "기타/미분류"],
            "question_types": [q for q in QUESTION_TYPES if q != "단순 강의·교재 문의/기타"],
        },
        "records": records,
    }

    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    if "__DATA_JSON__" not in template:
        raise RuntimeError("템플릿에서 __DATA_JSON__ 플레이스홀더를 찾을 수 없습니다.")

    safe_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    html = template.replace("__DATA_JSON__", safe_json, 1)
    _atomic_write(OUT_PATH, html)
    _atomic_write(DOCS_OUT_PATH, html)
    nojekyll = DOCS_DIR / ".nojekyll"
    if not nojekyll.exists():
        nojekyll.write_text("", encoding="utf-8")
    log.info(
        "대시보드 생성 완료: %s, %s (총 %d건, 분류 완료 %d건)",
        OUT_PATH,
        DOCS_OUT_PATH,
        len(records),
        classified_cnt,
    )
    print(f"대시보드 생성 완료: {OUT_PATH} & {DOCS_OUT_PATH} (총 {len(records)}건, 분류 완료 {classified_cnt}건)")
    return OUT_PATH


if __name__ == "__main__":
    build()
