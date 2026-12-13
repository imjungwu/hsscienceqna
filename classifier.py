"""Gemini API(google-genai) Structured Output 기반 통합과학 Q&A 자동 분류기."""

from __future__ import annotations

import argparse
import asyncio
import enum
import json
import os
import random
import sqlite3
import sys
from typing import Any, Dict, List, Literal, Optional, Tuple

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field

from common import connect, get_logger, load_env, now_iso
from curriculum import (
    QUESTION_TYPES,
    SUBJECTS,
    SUB_TO_MAJOR,
    all_major_units,
    all_sub_units,
    curriculum_prompt_text,
)

log = get_logger("classifier")
DEFAULT_MODEL = "gemini-3.5-flash-lite"
FALLBACK_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.7-flash",
    "gemini-3.8-flash",
    "gemini-4-hydrogen",
    "gemini-3.5-flash",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
]
RETRYABLE_CODES = {429, 500, 503, 504}


class RatePacer:
    """전역 요청 간격 및 429 쿨다운을 동기화해 재시도 폭주(thundering herd)를 방지한다."""

    def __init__(self, min_interval: float = 2.5) -> None:
        self._lock = asyncio.Lock()
        self._min_interval = min_interval
        self._next_allowed = 0.0

    async def wait_turn(self) -> None:
        async with self._lock:
            loop = asyncio.get_running_loop()
            now = loop.time()
            if self._next_allowed > now:
                await asyncio.sleep(self._next_allowed - now)
                now = loop.time()
            self._next_allowed = now + self._min_interval

    async def backoff(self, delay: float) -> None:
        async with self._lock:
            loop = asyncio.get_running_loop()
            target = loop.time() + delay
            if target > self._next_allowed:
                self._next_allowed = target

MajorUnitEnum = enum.Enum("MajorUnitEnum", {u: u for u in all_major_units()}, type=str)
SubUnitEnum = enum.Enum("SubUnitEnum", {u: u for u in all_sub_units()}, type=str)


class Classification(BaseModel):
    is_science_question: bool = Field(
        description="통합과학 교과 내용(개념/자료/실험/문제) 질문이면 true, 학습법/교재배송/강의일정/오타/인사 등 행정·비과학 문의면 false"
    )
    subject: Literal["통합과학1", "통합과학2", "기타/미분류"]
    major_unit: MajorUnitEnum
    sub_unit: SubUnitEnum
    core_concept: str = Field(description="구체적 핵심 개념명 (예: 빅뱅 우주론과 원소의 생성, 운동량과 충격량)")
    question_type: Literal[
        "개념 이해",
        "오개념/혼동",
        "자료/그래프 해석",
        "문제 풀이",
        "단순 강의·교재 문의/기타",
    ]
    confusion_summary: str = Field(
        description="교재 집필자 관점에서 학생이 정확히 무엇을 헷갈려하는지 한국어 1문장 요약"
    )
    keywords: List[str] = Field(description="핵심 과학 개념 키워드 2~4개")


class BatchClassificationItem(Classification):
    key: str = Field(description="입력에 주어진 게시글 식별 키 (예: megastudy:3690)")


class BatchClassification(BaseModel):
    items: List[BatchClassificationItem]


SYSTEM_INSTRUCTION = f"""너는 고등학교 통합과학(2022 개정 교육과정) 교재 집필자 관점에서 인강 Q&A 게시글을 분석하는 전문가다.
아래 교육과정 단원표와 성취기준을 바탕으로 각 Q&A를 정확하게 판별·분류하라.

[2022 개정 통합과학 1·2 단원 체계]
{curriculum_prompt_text()}

[질문 유형 정의]
- 개념 이해: 원리·정의·인과관계 등 핵심 개념 자체를 이해하지 못해 묻는 질문
- 오개념/혼동: 서로 다른 개념·조건·용어를 잘못 연결하거나 반대로 알고 있어 교정이 필요한 질문
- 자료/그래프 해석: 표, 그래프, 그림, 실험 결과, 스펙트럼, 모식도 해석이 막힌 질문
- 문제 풀이: 특정 문항의 보기 판별, 계산 과정, 조건 적용에서 막힌 질문
- 단순 강의·교재 문의/기타: 학습법·공부 계획 상담, 교재 배송·구매·PDF·오탈자 문의, 강의 업로드·커리큘럼·수강 방법 문의, 단순 인사/잡담 등 과학과 무관한 행정·일반 문의

[핵심 분석 규칙]
1. 반드시 [학생 질문]과 [조교/강사 답변]을 함께 종합적으로 읽고 분석하라. 학생 질문에 문항 번호나 단편적 표현만 적혀 있더라도, 답변 본문에 제시된 개념·법칙·현상 설명을 근거로 정확한 subject, major_unit, sub_unit, core_concept을 특정하라.
2. 학습법 질문, 교재 배송/입고/오탈자 질문, 강의 일정/커리큘럼 질문 등 과학과 직접 관련이 없는 행정·일반 문의는 반드시 is_science_question = false 로 설정하고, subject/major_unit/sub_unit을 '기타/미분류', question_type을 '단순 강의·교재 문의/기타'로 분류하라.
3. 과학 내용 질문이면 is_science_question = true 로 두고, 반드시 '통합과학1' 또는 '통합과학2'의 가장 알맞은 major_unit과 sub_unit을 선택하라.
4. core_concept은 중단원보다 한 단계 더 구체적인 핵심 개념으로 적는다(예: '주계열성과 적색거성의 핵융합 단계 구분', '자유낙하와 수평 던진 운동의 연직 방향 가속도').
5. confusion_summary는 "학생이 ~와 ~를 혼동함" 또는 "학생이 ~조건을 놓쳐 ~라고 오해함"처럼 교재 집필 시 보완 포인트를 짚는 구체적 한국어 1문장으로 적는다.
6. keywords는 2~4개의 짧은 핵심 과학 용어로 적는다.
7. 배치 입력에서는 각 게시글에 적힌 key(예: megastudy:3690)를 빠짐없이 그대로 반환하라.
"""


def post_key(row: sqlite3.Row) -> str:
    return f"{row['site']}:{row['post_id']}"


def build_user_prompt(row: sqlite3.Row) -> str:
    q = (row["question_text"] or "")[:2000]
    a = (row["answer_text"] or "")[:2000]
    return (
        f"key: {post_key(row)}\n"
        f"제목: {row['title'] or ''}\n"
        f"강의/태그: {row['lecture_tag'] or '없음'}\n\n"
        f"[학생 질문]\n{q}\n\n"
        f"[조교/강사 답변]\n{a}"
    )


def build_batch_prompt(rows: List[sqlite3.Row]) -> str:
    blocks = []
    for idx, row in enumerate(rows, 1):
        blocks.append(f"=== [POST {idx}/{len(rows)}] ===\n{build_user_prompt(row)}")
    return (
        f"아래 {len(rows)}개의 Q&A를 모두 분석하여 각 게시글의 key와 함께 items 배열로 반환하라.\n\n"
        + "\n\n".join(blocks)
    )


def normalize_result(parsed: Classification) -> Dict[str, Any]:
    sub_val = parsed.sub_unit.value if isinstance(parsed.sub_unit, enum.Enum) else str(parsed.sub_unit)
    major_val = parsed.major_unit.value if isinstance(parsed.major_unit, enum.Enum) else str(parsed.major_unit)
    subj_val = parsed.subject

    if sub_val in SUB_TO_MAJOR:
        subj_val, major_val = SUB_TO_MAJOR[sub_val]
    elif subj_val not in SUBJECTS:
        subj_val = "기타/미분류"
        major_val = "기타/미분류"
        sub_val = "기타/미분류"

    qtype_val = parsed.question_type if parsed.question_type in QUESTION_TYPES else "단순 강의·교재 문의/기타"
    is_science = (
        bool(parsed.is_science_question)
        and subj_val in ("통합과학1", "통합과학2")
        and major_val != "기타/미분류"
        and sub_val != "기타/미분류"
        and qtype_val != "단순 강의·교재 문의/기타"
    )
    if not is_science:
        subj_val = "기타/미분류"
        major_val = "기타/미분류"
        sub_val = "기타/미분류"
        qtype_val = "단순 강의·교재 문의/기타"

    kws = [k.strip() for k in (parsed.keywords or []) if k and k.strip()][:4]
    return {
        "is_science_question": is_science,
        "subject": subj_val,
        "major_unit": major_val,
        "sub_unit": sub_val,
        "core_concept": (parsed.core_concept or "").strip(),
        "question_type": qtype_val,
        "confusion_summary": (parsed.confusion_summary or "").strip(),
        "keywords": kws,
    }


def fetch_targets(
    conn: sqlite3.Connection,
    site: str,
    limit: Optional[int],
    reclassify: bool,
) -> List[sqlite3.Row]:
    where = [
        "p.status = 'ok'",
        "COALESCE(TRIM(p.question_text), '') <> ''",
        "COALESCE(TRIM(p.answer_text), '') <> ''",
    ]
    params: List[Any] = []
    if site != "all":
        where.append("p.site = ?")
        params.append(site)
    else:
        where.append("p.site IN ('megastudy', 'megastudy_bgb')")
    if reclassify:
        where.append(
            "NOT EXISTS (SELECT 1 FROM classifications c WHERE c.site = p.site AND c.post_id = p.post_id AND COALESCE(c.source, 'ai') = 'human')"
        )
    else:
        where.append(
            "NOT EXISTS (SELECT 1 FROM classifications c WHERE c.site = p.site AND c.post_id = p.post_id)"
        )
    sql = f"""
        SELECT p.site, p.post_id, p.title, p.lecture_tag, p.question_text, p.answer_text
        FROM posts p
        WHERE {' AND '.join(where)}
        ORDER BY p.posted_at ASC, p.id ASC
    """
    if limit is not None and limit > 0:
        sql += " LIMIT ?"
        params.append(limit)
    return conn.execute(sql, params).fetchall()


def upsert_classification(
    conn: sqlite3.Connection,
    site: str,
    post_id: str,
    result: Dict[str, Any],
    model: str,
) -> None:
    conn.execute(
        """
        INSERT INTO classifications (
            site, post_id, subject, major_unit, sub_unit,
            core_concept, question_type, confusion_summary, keywords,
            model, classified_at, source
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ai')
        ON CONFLICT(site, post_id) DO UPDATE SET
            subject = excluded.subject,
            major_unit = excluded.major_unit,
            sub_unit = excluded.sub_unit,
            core_concept = excluded.core_concept,
            question_type = excluded.question_type,
            confusion_summary = excluded.confusion_summary,
            keywords = excluded.keywords,
            model = excluded.model,
            classified_at = excluded.classified_at,
            source = 'ai'
        WHERE COALESCE(classifications.source, 'ai') <> 'human'
        """,
        (
            site,
            post_id,
            result["subject"],
            result["major_unit"],
            result["sub_unit"],
            result["core_concept"],
            result["question_type"],
            result["confusion_summary"],
            json.dumps(result["keywords"], ensure_ascii=False),
            model,
            now_iso(),
        ),
    )
    conn.commit()


def mark_excluded(conn: sqlite3.Connection, site: str, post_id: str) -> None:
    conn.execute("DELETE FROM classifications WHERE site = ? AND post_id = ?", (site, post_id))
    conn.execute(
        "UPDATE posts SET status = 'excluded', updated_at = ? WHERE site = ? AND post_id = ?",
        (now_iso(), site, post_id),
    )
    conn.commit()


async def _call_gemini_schema(
    client: genai.Client,
    pacer: RatePacer,
    model: str,
    prompt: str,
    schema_cls: type[BaseModel],
    label: str,
    timeout_s: int = 90,
) -> Tuple[Optional[BaseModel], Optional[str], bool]:
    cfg = types.GenerateContentConfig(
        system_instruction=SYSTEM_INSTRUCTION,
        response_mime_type="application/json",
        response_schema=schema_cls,
    )
    for attempt in range(4):
        try:
            await pacer.wait_turn()
            resp = await asyncio.wait_for(
                client.aio.models.generate_content(
                    model=model,
                    contents=prompt,
                    config=cfg,
                ),
                timeout=timeout_s,
            )
            parsed = getattr(resp, "parsed", None)
            if parsed is None:
                parsed = schema_cls.model_validate_json(resp.text)
            elif not isinstance(parsed, schema_cls):
                parsed = schema_cls.model_validate(parsed)
            return parsed, None, False
        except genai_errors.APIError as exc:
            code = getattr(exc, "code", None)
            err_str = str(exc)
            if code == 404:
                return None, f"MODEL_NOT_FOUND:{exc}", False
            if code == 429 and ("PerDay" in err_str or "GenerateRequestsPerDay" in err_str):
                return None, f"DAILY_QUOTA:{exc}", True
            if code in RETRYABLE_CODES and attempt < 3:
                delay = min(20.0, (2 ** (attempt + 1))) + random.uniform(0.5, 1.5)
                log.warning("[%s|%s] API %s 재시도 (%d/4) %.1fs 쿨다운", model, label, code, attempt + 1, delay)
                await pacer.backoff(delay)
                await asyncio.sleep(delay)
                continue
            return None, f"APIError({code}): {exc}", code in RETRYABLE_CODES
        except (asyncio.TimeoutError, TimeoutError) as exc:
            if attempt < 3:
                delay = min(20.0, (2 ** (attempt + 1))) + random.uniform(0.5, 1.5)
                log.warning("[%s|%s] 타임아웃 재시도 (%d/4) %.1fs 후", model, label, attempt + 1, delay)
                await asyncio.sleep(delay)
                continue
            return None, f"Timeout: {exc}", True
        except Exception as exc:  # noqa: BLE001
            return None, f"Error: {exc}", False
    return None, "Max retries exceeded", True


async def classify_one(
    client: genai.Client,
    pacer: RatePacer,
    model: str,
    row: sqlite3.Row,
) -> Tuple[str, str, Optional[Dict[str, Any]], Optional[str]]:
    key = post_key(row)
    parsed, err, _ = await _call_gemini_schema(
        client=client,
        pacer=pacer,
        model=model,
        prompt=build_user_prompt(row),
        schema_cls=Classification,
        label=key,
        timeout_s=60,
    )
    if err or parsed is None:
        return row["site"], row["post_id"], None, err
    assert isinstance(parsed, Classification)
    return row["site"], row["post_id"], normalize_result(parsed), None


async def classify_batch(
    client: genai.Client,
    pacer: RatePacer,
    model: str,
    rows: List[sqlite3.Row],
    batch_idx: int,
) -> List[Tuple[str, str, Optional[Dict[str, Any]], Optional[str]]]:
    if len(rows) == 1:
        return [await classify_one(client, pacer, model, rows[0])]

    label = f"batch-{batch_idx}({len(rows)})"
    parsed, err, rate_or_timeout = await _call_gemini_schema(
        client=client,
        pacer=pacer,
        model=model,
        prompt=build_batch_prompt(rows),
        schema_cls=BatchClassification,
        label=label,
        timeout_s=120,
    )
    if err and (err.startswith("MODEL_NOT_FOUND:") or err.startswith("DAILY_QUOTA:")):
        return [(r["site"], r["post_id"], None, err) for r in rows]
    if rate_or_timeout and parsed is None:
        return [(r["site"], r["post_id"], None, err) for r in rows]

    mapped: Dict[str, Dict[str, Any]] = {}
    if parsed is not None and isinstance(parsed, BatchClassification):
        for item in parsed.items:
            k = (item.key or "").strip()
            if k:
                mapped[k] = normalize_result(item)

    results: List[Tuple[str, str, Optional[Dict[str, Any]], Optional[str]]] = []
    missing: List[sqlite3.Row] = []
    for r in rows:
        k = post_key(r)
        if k in mapped:
            results.append((r["site"], r["post_id"], mapped[k], None))
        else:
            missing.append(r)

    if missing:
        log.warning("[%s] 응답 누락/파싱 실패 %d건 단건 폴백 처리", label, len(missing))
        for r in missing:
            results.append(await classify_one(client, pacer, model, r))

    return results


async def run_async(args: argparse.Namespace) -> int:
    load_env()
    if not os.environ.get("GEMINI_API_KEY"):
        log.error("GEMINI_API_KEY가 설정되어 있지 않습니다. 프로젝트 루트의 .env 파일에 GEMINI_API_KEY를 추가해 주세요.")
        return 2

    client = genai.Client()
    conn = connect()
    try:
        rows = fetch_targets(conn, args.site, args.limit, args.reclassify)
        total = len(rows)
        if total == 0:
            log.info("분류할 대상 게시글이 없습니다.")
            return 0

        batch_size = max(1, args.batch_size)
        concurrency = max(1, args.concurrency)
        batches = [rows[i : i + batch_size] for i in range(0, total, batch_size)]
        log.info(
            "분류 시작: 총 %d건 (%d배치, batch_size=%d, model=%s, concurrency=%d)",
            total,
            len(batches),
            batch_size,
            args.model,
            concurrency,
        )

        pacer = RatePacer(min_interval=args.interval)
        model_chain = [args.model] + [m for m in FALLBACK_MODELS if m != args.model]
        queue: asyncio.Queue[Tuple[int, List[sqlite3.Row]]] = asyncio.Queue()
        for idx, b in enumerate(batches, 1):
            queue.put_nowait((idx, b))

        state: Dict[str, Any] = {
            "ok": 0,
            "excluded": 0,
            "err": 0,
            "done": 0,
            "model_idx": 0,
            "all_exhausted": False,
        }
        db_lock = asyncio.Lock()
        model_lock = asyncio.Lock()

        def _should_switch(results: List[Tuple[str, str, Optional[Dict[str, Any]], Optional[str]]]) -> bool:
            if not results:
                return False
            switch_tokens = ("MODEL_NOT_FOUND:", "DAILY_QUOTA:", "APIError(503)", "APIError(429)", "Max retries", "Timeout:")
            return all(
                r is None and err and any(tok in err for tok in switch_tokens)
                for _, _, r, err in results
            )

        async def worker() -> None:
            while True:
                b_idx, b_rows = await queue.get()
                try:
                    if state["all_exhausted"]:
                        async with db_lock:
                            for site, post_id, _, _ in [(r["site"], r["post_id"], None, None) for r in b_rows]:
                                state["done"] += 1
                                state["err"] += 1
                                log.error("[%d/%d] 모델 소진 실패 %s:%s", state["done"], total, site, post_id)
                        continue

                    used_model = model_chain[state["model_idx"]]
                    batch_results = await classify_batch(client, pacer, used_model, b_rows, b_idx)

                    if _should_switch(batch_results):
                        reason = (batch_results[0][3] or "unknown")[:120]
                        async with model_lock:
                            if not state["all_exhausted"] and model_chain[state["model_idx"]] == used_model:
                                state["model_idx"] += 1
                                if state["model_idx"] < len(model_chain):
                                    nxt = model_chain[state["model_idx"]]
                                    log.warning("[MODEL SWITCH] %s -> %s (사유: %s)", used_model, nxt, reason)
                                else:
                                    state["all_exhausted"] = True
                                    log.error("사용 가능한 모든 모델이 소진/장애 상태입니다.")
                        if not state["all_exhausted"]:
                            queue.put_nowait((b_idx, b_rows))
                            continue

                    async with db_lock:
                        for site, post_id, res, err in batch_results:
                            state["done"] += 1
                            done_cnt = state["done"]
                            if res is None:
                                state["err"] += 1
                                log.error("[%d/%d] 실패 %s:%s -> %s", done_cnt, total, site, post_id, err)
                                continue
                            if not res["is_science_question"]:
                                mark_excluded(conn, site, post_id)
                                state["excluded"] += 1
                                log.info(
                                    "[%d/%d] [EXCLUDED] %s:%s (%s) — %s",
                                    done_cnt,
                                    total,
                                    site,
                                    post_id,
                                    res["question_type"],
                                    res["confusion_summary"] or res["core_concept"],
                                )
                                continue
                            upsert_classification(conn, site, post_id, res, used_model)
                            state["ok"] += 1
                            log.info(
                                "[%d/%d] [%s] %s:%s -> %s > %s (%s)",
                                done_cnt,
                                total,
                                used_model,
                                site,
                                post_id,
                                res["major_unit"],
                                res["sub_unit"],
                                res["question_type"],
                            )
                finally:
                    queue.task_done()

        workers = [asyncio.create_task(worker()) for _ in range(concurrency)]
        await queue.join()
        for w in workers:
            w.cancel()
        await asyncio.gather(*workers, return_exceptions=True)

        if state["all_exhausted"]:
            log.error("모든 모델 소진으로 일부 분류가 완료되지 않았습니다.")
            return 4

        log.info(
            "분류 완료 — 과학 Q&A 반영: %d건, 비과학 제외: %d건, 실패: %d건",
            state["ok"],
            state["excluded"],
            state["err"],
        )
        return 0 if state["err"] == 0 else 1
    finally:
        conn.close()


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Gemini API 기반 통합과학 Q&A 자동 분류기")
    p.add_argument("--site", choices=["all", "megastudy", "megastudy_bgb"], default="all")
    p.add_argument("--limit", type=int, default=None, help="최대 분류 건수 (테스트용)")
    p.add_argument("--model", default=DEFAULT_MODEL, help=f"Gemini 모델 ID (기본 {DEFAULT_MODEL})")
    p.add_argument("--batch-size", type=int, default=20, help="API 1회 호출당 묶음 분류 건수 (기본 20)")
    p.add_argument("--concurrency", type=int, default=2, help="동시 워커 수 (기본 2)")
    p.add_argument("--interval", type=float, default=2.5, help="요청 최소 간격 초 (기본 2.5)")
    p.add_argument("--reclassify", action="store_true", help="이미 분류된 게시글도 다시 분류")
    return p.parse_args()


def main() -> None:
    args = parse_args()
    sys.exit(asyncio.run(run_async(args)))


if __name__ == "__main__":
    main()
