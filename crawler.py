"""메가스터디(J&B · 배기범 AXIS) 통합과학 Q&A Playwright 증분 크롤러."""

from __future__ import annotations

import argparse
import json
import math
import random
import re
import sqlite3
import sys
import time
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple, TypeVar
from urllib.parse import urlparse

from playwright.sync_api import Browser, BrowserContext, Dialog, Page, sync_playwright

from common import (
    AUTH_DIR,
    DEBUG_DIR,
    connect,
    ensure_dirs,
    get_logger,
    normalize_text,
    now_iso,
    parse_date,
)

T = TypeVar("T")
log = get_logger("crawler")

MEGA_AX_BASE = "https://www.megastudy.net/teacher_v2/bbs"

MEGA_JB_LOGIN_URL = (
    "https://www.megastudy.net/teacher_v2/bbs/bbs_list.asp"
    "?tec_cd=jnbsci&dom_cd=4&HomeCd=231&brd_cd=960&brd_kbn=qnabbs"
)
MEGA_JB_COMMON_QS = (
    "tec_nm=%uC815%uD6C8%uAD6C%26%uBC31%uD638&tec_type=1"
    "&brd_cd=960&brd_kbn=qnabbs&dom_cd=4&LeftMenuCd=&LeftSubCd=0&HomeCd=231"
    "&lst_type=&OptVw=false&cat_cd=&lec_cd=&chr_cd=60687"
    "&sub_nm=&ans_yn=&my_qna=&smode=1&sword="
    "&tec_cd=jnbsci&org_tec_cd=jnbsci&brd_tbl=MS_BRD_TEC960"
)

MEGA_BGB_LOGIN_URL = (
    "https://www.megastudy.net/teacher_v2/bbs/bbs_list.asp"
    "?tec_cd=goodwill96&dom_cd=4&HomeCd=176&brd_cd=856&brd_kbn=qnabbs"
)
MEGA_BGB_COMMON_QS = (
    "tec_nm=%uBC30%uAE30%uBC94&tec_type=1"
    "&brd_cd=856&brd_kbn=qnabbs&dom_cd=4&LeftMenuCd=&LeftSubCd=0&HomeCd=176"
    "&lst_type=&OptVw=false&cat_cd=&lec_cd=&chr_cd=60660"
    "&sub_nm=&ans_yn=&my_qna=&smode=1&sword="
    "&tec_cd=goodwill96&org_tec_cd=goodwill96&brd_tbl=MS_BRD_TEC856"
)


@dataclass
class ListRow:
    post_id: str
    url: str
    title: str
    author: str
    author_date: str
    posted_at: Optional[str]
    lecture_tag: str
    locked: bool = False
    answered: bool = False
    is_notice: bool = False
    num: str = ""
    fetch_url: str = ""


def polite_sleep(min_s: float = 0.3, max_s: float = 0.8) -> None:
    time.sleep(random.uniform(min_s, max_s))


def with_retry(fn: Callable[[], T], tries: int = 4, label: str = "op") -> T:
    last_exc: Optional[Exception] = None
    for i in range(tries):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if i == tries - 1:
                break
            delay = (2 ** i) + random.uniform(0.2, 1.0)
            log.warning("%s 실패 (%d/%d): %s — %.1fs 후 재시도", label, i + 1, tries, exc, delay)
            time.sleep(delay)
    assert last_exc is not None
    raise last_exc


class SiteAdapter:
    site: str = ""
    auth_key: str = ""
    requires_login: bool = True

    def entry_url(self) -> str:
        return self.list_url(1)

    def list_url(self, page_no: int) -> str:
        raise NotImplementedError

    def is_logged_in(self, page: Page) -> bool:
        try:
            body_text = page.locator("body").inner_text(timeout=3000)
        except Exception:
            return False
        return "로그아웃" in body_text or "LOGOUT" in body_text.upper()

    def wait_list_ready(self, page: Page) -> None:
        page.wait_for_load_state("domcontentloaded", timeout=15000)
        time.sleep(0.6)

    def iter_list(self, page: Page, page_no: int) -> List[ListRow]:
        raise NotImplementedError

    def _fetch_list_rows(self, page: Page, page_no: int) -> List[ListRow]:
        polite_sleep(0.2, 0.4)
        url = self.list_url(page_no)
        with_retry(
            lambda: page.goto(url, wait_until="domcontentloaded", timeout=25000),
            label=f"{self.site} probe p{page_no}",
        )
        self.wait_list_ready(page)
        return [r for r in self.iter_list(page, page_no) if not r.is_notice]

    def _probe_last_page(self, page: Page, initial_cand: int, max_pages: int) -> int:
        cand = max(1, min(max_pages, initial_cand))
        rows = self._fetch_list_rows(page, cand)
        while not rows and cand > 1:
            cand -= 1
            rows = self._fetch_list_rows(page, cand)
        while rows and cand < max_pages:
            nxt = self._fetch_list_rows(page, cand + 1)
            if not nxt:
                break
            cand += 1
            rows = nxt
        return cand

    def discover_last_page(self, page: Page, max_pages: int) -> int:
        return self._probe_last_page(page, 1, max_pages)

    def open_detail(self, page: Page, row: ListRow, dialog_msgs: List[str]) -> Dict[str, str]:
        raise NotImplementedError

    def parse_detail(self, page: Page) -> Dict[str, str]:
        raise NotImplementedError


class MegastudyAdapter(SiteAdapter):
    requires_login = True

    def __init__(
        self,
        site: str,
        login_url: str,
        common_qs: str,
        auth_key: str = "megastudy",
    ) -> None:
        self.site = site
        self.login_url = login_url
        self.common_qs = common_qs
        self.auth_key = auth_key

    def entry_url(self) -> str:
        return self.login_url

    def list_url(self, page_no: int) -> str:
        tmp = f"{random.random():.15f}"
        return f"{MEGA_AX_BASE}/bbs_list_ax.asp?{self.common_qs}&page={page_no}&TmpFlg={tmp}"

    def detail_ax_url(self, post_id: str, page_no: int = 1) -> str:
        tmp = f"{random.random():.15f}"
        return (
            f"{MEGA_AX_BASE}/bbs_view_ax.asp?{self.common_qs}"
            f"&page={page_no}&idx={post_id}&DaulEditInstalled=false&TmpFlg={tmp}"
        )

    def public_url(self, post_id: str) -> str:
        return (
            f"{self.login_url}#bbs_view_ax.asp?{self.common_qs}"
            f"&page=1&idx={post_id}&DaulEditInstalled=false"
        )

    def wait_list_ready(self, page: Page) -> None:
        page.wait_for_load_state("domcontentloaded", timeout=15000)
        try:
            page.wait_for_selector("table.commonBoardList tbody tr", timeout=8000)
        except Exception:
            pass
        time.sleep(0.4)

    def discover_last_page(self, page: Page, max_pages: int) -> int:
        rows = self._fetch_list_rows(page, 1)
        if not rows:
            return 1
        per_page = max(1, len(rows))
        first_num = int(rows[0].num) if rows[0].num.isdigit() else 0
        est_cand = math.ceil(first_num / per_page) if first_num > 0 else 10
        last_page = self._probe_last_page(page, est_cand, max_pages)
        log.info(
            "[%s] 마지막 페이지 탐색 완료: %d페이지 (1페이지 첫 글 번호=%s, 페이지당 %d건)",
            self.site,
            last_page,
            rows[0].num or "?",
            per_page,
        )
        return last_page

    def iter_list(self, page: Page, page_no: int) -> List[ListRow]:
        raw_rows = page.evaluate(
            """() => {
                const trs = Array.from(document.querySelectorAll('table.commonBoardList tbody tr'));
                return trs.map(tr => {
                    const tds = Array.from(tr.querySelectorAll('td'));
                    const isNotice = tr.classList.contains('top') || !!tr.querySelector('.study__header--icon');
                    if (!isNotice && tds.length < 6) return null;
                    const a = tr.querySelector('td.subject a');
                    const onclick = a ? (a.getAttribute('onclick') || '') : '';
                    const title = a ? (a.innerText || '').trim() : (tr.querySelector('td.subject')?.innerText || '').trim();
                    const num = tds[0] ? (tds[0].innerText || '').trim() : '';
                    const cat = tds.length >= 6 ? (tds[1].innerText || '').trim() : '';
                    const author = tds.length >= 6 ? (tds[3].innerText || '').trim() : '';
                    const dateText = tds.length >= 6 ? (tds[4].innerText || '').trim() : '';
                    const state = tds.length >= 6 ? (tds[5].innerText || '').trim() : '';
                    const hasLock = !!tr.querySelector('img[alt*="비밀"], .ic_lock, .lock');
                    return { isNotice, onclick, title, num, cat, author, dateText, state, hasLock };
                }).filter(Boolean);
            }"""
        )

        rows: List[ListRow] = []
        for item in raw_rows:
            is_notice = bool(item["isNotice"])
            onclick = item["onclick"] or ""
            title = normalize_text(item["title"])
            author_date = (item["dateText"] or "").strip()
            posted_at = parse_date(author_date)

            if is_notice or "fncQnAView('notice'" in onclick:
                rows.append(
                    ListRow(
                        post_id=f"notice:{item['num'] or title[:20]}",
                        url="",
                        title=title,
                        author="",
                        author_date=author_date,
                        posted_at=posted_at,
                        lecture_tag="",
                        is_notice=True,
                    )
                )
                continue

            m = re.search(r"fncQnAView\(\s*['\"]qna['\"]\s*,\s*(\d+)", onclick)
            locked = bool(item["hasLock"]) or ("비공개" in onclick) or ("비밀" in onclick) or not m
            answered = "완료" in (item["state"] or "")
            num_str = (item["num"] or "").strip()
            if m:
                post_id = m.group(1)
                fetch_url = self.detail_ax_url(post_id, page_no)
                pub_url = self.public_url(post_id)
            else:
                safe_num = num_str or "x"
                post_id = f"locked_{safe_num}_{author_date}"
                fetch_url = ""
                pub_url = self.login_url

            rows.append(
                ListRow(
                    post_id=post_id,
                    url=pub_url,
                    title=title,
                    author=(item["author"] or "").strip(),
                    author_date=author_date,
                    posted_at=posted_at,
                    lecture_tag=(item["cat"] or "").strip(),
                    locked=locked,
                    answered=answered,
                    is_notice=False,
                    num=num_str,
                    fetch_url=fetch_url,
                )
            )
        return rows

    def open_detail(self, page: Page, row: ListRow, dialog_msgs: List[str]) -> Dict[str, str]:
        polite_sleep()
        target = row.fetch_url or row.url
        with_retry(
            lambda: page.goto(target, wait_until="domcontentloaded", timeout=20000),
            label=f"mega detail {row.post_id}",
        )
        time.sleep(0.4)
        if dialog_msgs:
            return {"status": "locked", "reason": dialog_msgs[-1]}
        body_text = page.locator("body").inner_text(timeout=3000)
        if "비공개 게시물" in body_text or "잘못된 접근" in body_text or "페이지를 찾을 수 없습니다" in body_text:
            return {"status": "locked", "reason": "접근 불가/비공개"}
        return self.parse_detail(page)

    def parse_detail(self, page: Page) -> Dict[str, str]:
        data = page.evaluate(
            """() => {
                const queEl = document.querySelector('#spanDaulQue')
                    || document.querySelector('.commonBoardView .viewContents');
                const ansEls = Array.from(document.querySelectorAll('[id^="spanDaulAns"]'));
                let answerText = ansEls.map(e => (e.innerText || '').trim()).filter(Boolean).join('\\n\\n---\\n\\n');
                if (!answerText) {
                    const views = document.querySelectorAll('.commonBoardView .viewContents');
                    if (views.length > 1) {
                        answerText = (views[1].innerText || '').trim();
                    }
                }
                const infoItems = Array.from(document.querySelectorAll('ul.qnaBoardView--info li'))
                    .map(li => (li.innerText || '').replace(/\\s+/g, ' ').trim())
                    .filter(t => t && !t.startsWith('북마크'));
                const lecLine = infoItems.find(t => t.startsWith('강의'));
                const chrLine = infoItems.find(t => t.startsWith('강좌'));
                const lectureTag = [lecLine, !lecLine ? chrLine : ''].filter(Boolean).join(' | ');
                return {
                    question_text: queEl ? (queEl.innerText || '') : '',
                    answer_text: answerText,
                    lecture_tag: lectureTag,
                };
            }"""
        )
        return {
            "question_text": normalize_text(data.get("question_text")),
            "answer_text": normalize_text(data.get("answer_text")),
            "lecture_tag": normalize_text(data.get("lecture_tag")),
        }


ADAPTERS: Dict[str, SiteAdapter] = {
    "megastudy": MegastudyAdapter(
        site="megastudy",
        login_url=MEGA_JB_LOGIN_URL,
        common_qs=MEGA_JB_COMMON_QS,
        auth_key="megastudy",
    ),
    "megastudy_bgb": MegastudyAdapter(
        site="megastudy_bgb",
        login_url=MEGA_BGB_LOGIN_URL,
        common_qs=MEGA_BGB_COMMON_QS,
        auth_key="megastudy",
    ),
}


def auth_state_path(site: str) -> Path:
    return AUTH_DIR / f"{site}.json"


def ensure_session(
    browser: Browser,
    adapter: SiteAdapter,
    relogin: bool = False,
    headless: bool = False,
) -> Tuple[BrowserContext, Page, List[str]]:
    state_file = auth_state_path(adapter.auth_key or adapter.site)
    ctx_kwargs: Dict[str, str] = {}
    if adapter.requires_login and state_file.exists() and not relogin:
        ctx_kwargs["storage_state"] = str(state_file)
        log.info("[%s] 저장된 세션 로드: %s", adapter.site, state_file.name)

    context = browser.new_context(**ctx_kwargs)
    page = context.new_page()
    dialog_msgs: List[str] = []

    def _on_dialog(dialog: Dialog) -> None:
        dialog_msgs.append(dialog.message)
        log.info("[%s] 알림창 감지(자동 닫기): %s", adapter.site, dialog.message)
        try:
            dialog.dismiss()
        except Exception:
            pass

    page.on("dialog", _on_dialog)

    if not adapter.requires_login:
        with_retry(
            lambda: page.goto(adapter.list_url(1), wait_until="domcontentloaded", timeout=25000),
            label=f"{adapter.site} list p1",
        )
        adapter.wait_list_ready(page)
        log.info("[%s] 비로그인 공개 게시판 접근 완료", adapter.site)
        return context, page, dialog_msgs

    with_retry(
        lambda: page.goto(adapter.entry_url(), wait_until="domcontentloaded", timeout=25000),
        label=f"{adapter.site} entry",
    )
    time.sleep(1.2)

    if relogin or not adapter.is_logged_in(page):
        if headless:
            context.close()
            raise RuntimeError(
                f"[{adapter.site}] 로그인 세션이 없거나 만료되었습니다. `--relogin --no-headless`로 재로그인해 주세요."
            )
        print(f"\n[{adapter.site}] 브라우저에서 로그인 완료 후 Enter를 누르세요...")
        sys.stdout.flush()
        input()
        with_retry(
            lambda: page.goto(adapter.entry_url(), wait_until="domcontentloaded", timeout=25000),
            label=f"{adapter.site} post-login",
        )
        time.sleep(1.0)
        context.storage_state(path=str(state_file))
        log.info("[%s] 세션 저장 완료: %s", adapter.site, state_file.name)
    else:
        log.info("[%s] 기존 로그인 세션 유효 확인", adapter.site)
        context.storage_state(path=str(state_file))

    return context, page, dialog_msgs


def inspect_site(browser: Browser, adapter: SiteAdapter, relogin: bool = False) -> None:
    ensure_dirs()
    context, page, dialog_msgs = ensure_session(browser, adapter, relogin=relogin)
    try:
        with_retry(
            lambda: page.goto(adapter.list_url(1), wait_until="domcontentloaded", timeout=25000),
            label=f"{adapter.site} inspect list",
        )
        adapter.wait_list_ready(page)

        list_html_path = DEBUG_DIR / f"{adapter.site}_list.html"
        list_png_path = DEBUG_DIR / f"{adapter.site}_list.png"
        list_html_path.write_text(page.content(), encoding="utf-8")
        page.screenshot(path=str(list_png_path), full_page=False)

        rows = adapter.iter_list(page, 1)
        log.info("[%s] 1페이지 파싱 건수: %d건", adapter.site, len(rows))
        sample_rows = [r for r in rows if not r.is_notice and not r.locked][:3]
        detail_preview: Optional[Dict[str, str]] = None
        if sample_rows:
            dialog_msgs.clear()
            detail_preview = adapter.open_detail(page, sample_rows[0], dialog_msgs)
            (DEBUG_DIR / f"{adapter.site}_detail.html").write_text(page.content(), encoding="utf-8")
            page.screenshot(path=str(DEBUG_DIR / f"{adapter.site}_detail.png"), full_page=False)

        meta = {
            "list_count": len(rows),
            "sample_rows": [r.__dict__ for r in rows[:5]],
            "detail_preview": detail_preview,
        }
        (DEBUG_DIR / f"{adapter.site}_meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        log.info("[%s] DOM 덤프 저장 완료: data/debug/%s_*", adapter.site, adapter.site)
    finally:
        context.close()


def upsert_post(
    conn: sqlite3.Connection,
    site: str,
    row: ListRow,
    detail: Dict[str, str],
    status: str = "ok",
) -> None:
    now = now_iso()
    lecture_tag = detail.get("lecture_tag") or row.lecture_tag or ""
    conn.execute(
        """
        INSERT INTO posts (
            site, post_id, url, title, author, author_date, posted_at,
            lecture_tag, question_text, answer_text, status, crawled_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(site, post_id) DO UPDATE SET
            url = excluded.url,
            title = excluded.title,
            author = excluded.author,
            author_date = excluded.author_date,
            posted_at = excluded.posted_at,
            lecture_tag = CASE WHEN excluded.lecture_tag <> '' THEN excluded.lecture_tag ELSE posts.lecture_tag END,
            question_text = excluded.question_text,
            answer_text = excluded.answer_text,
            status = excluded.status,
            updated_at = excluded.updated_at
        """,
        (
            site,
            row.post_id,
            row.url,
            row.title,
            row.author,
            row.author_date,
            row.posted_at,
            lecture_tag,
            normalize_text(detail.get("question_text")),
            normalize_text(detail.get("answer_text")),
            status,
            now,
            now,
        ),
    )
    conn.commit()


def existing_post_ids(conn: sqlite3.Connection, site: str) -> set[str]:
    cur = conn.execute(
        "SELECT post_id FROM posts WHERE site = ? AND status IN ('ok', 'excluded')",
        (site,),
    )
    return {r[0] for r in cur.fetchall()}


def update_crawl_state(conn: sqlite3.Connection, site: str, last_page: Optional[int] = None) -> None:
    row = conn.execute(
        """
        SELECT MIN(posted_at), MAX(posted_at), COUNT(*)
        FROM posts WHERE site = ? AND status IN ('ok', 'excluded')
        """,
        (site,),
    ).fetchone()
    newest_row = conn.execute(
        """
        SELECT post_id FROM posts
        WHERE site = ? AND status IN ('ok', 'excluded')
        ORDER BY posted_at DESC, CAST(post_id AS INTEGER) DESC, id DESC
        LIMIT 1
        """,
        (site,),
    ).fetchone()
    conn.execute(
        """
        INSERT INTO crawl_state(
            site, last_crawled_at, oldest_posted_at, newest_posted_at,
            newest_post_id, last_page_seen, total_saved
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(site) DO UPDATE SET
            last_crawled_at = excluded.last_crawled_at,
            oldest_posted_at = excluded.oldest_posted_at,
            newest_posted_at = excluded.newest_posted_at,
            newest_post_id = excluded.newest_post_id,
            last_page_seen = COALESCE(excluded.last_page_seen, crawl_state.last_page_seen),
            total_saved = excluded.total_saved
        """,
        (
            site,
            now_iso(),
            row[0] if row else None,
            row[1] if row else None,
            newest_row[0] if newest_row else None,
            last_page,
            row[2] if row else 0,
        ),
    )
    conn.commit()


def crawl_site(
    browser: Browser,
    conn: sqlite3.Connection,
    adapter: SiteAdapter,
    days: int,
    limit: int,
    max_pages: int,
    relogin: bool,
    refresh_unanswered: bool,
    headless: bool = False,
) -> Tuple[int, int, int]:
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    known_ids = existing_post_ids(conn, adapter.site)
    saved = 0
    skipped = 0
    errors = 0

    context, page, dialog_msgs = ensure_session(browser, adapter, relogin=relogin, headless=headless)
    try:
        if refresh_unanswered:
            q_sql = """
                SELECT post_id, url, title, author, author_date, posted_at, lecture_tag
                FROM posts
                WHERE site = ? AND status = 'ok' AND (answer_text IS NULL OR answer_text = '')
                ORDER BY id DESC
            """
            q_params: Tuple[object, ...] = (adapter.site,)
            if limit > 0:
                q_sql += " LIMIT ?"
                q_params = (adapter.site, limit)
            rows_to_refresh = conn.execute(q_sql, q_params).fetchall()
            log.info("[%s] 미답변 갱신 대상: %d건", adapter.site, len(rows_to_refresh))
            for r in rows_to_refresh:
                fetch_url = (
                    adapter.detail_ax_url(r["post_id"])
                    if isinstance(adapter, MegastudyAdapter)
                    else (r["url"] or "")
                )
                row = ListRow(
                    post_id=r["post_id"],
                    url=r["url"] or "",
                    title=r["title"] or "",
                    author=r["author"] or "",
                    author_date=r["author_date"] or "",
                    posted_at=r["posted_at"],
                    lecture_tag=r["lecture_tag"] or "",
                    fetch_url=fetch_url,
                )
                dialog_msgs.clear()
                try:
                    detail = adapter.open_detail(page, row, dialog_msgs)
                    if detail.get("status") != "locked" and normalize_text(detail.get("answer_text")):
                        upsert_post(conn, adapter.site, row, detail, status="ok")
                        saved += 1
                except Exception as exc:  # noqa: BLE001
                    log.error("[%s] 갱신 실패 %s: %s", adapter.site, row.post_id, exc)
                    errors += 1
            return saved, skipped, errors

        last_page = adapter.discover_last_page(page, max_pages)
        limit_label = str(limit) if limit > 0 else "전체"
        log.info("[%s] 오래된 글(%d페이지) → 최신 글(1페이지) 순 수집 시작 (목표=%s)", adapter.site, last_page, limit_label)

        stop_all = False
        for page_no in range(last_page, 0, -1):
            if stop_all or (limit > 0 and saved >= limit):
                break
            polite_sleep()
            url = adapter.list_url(page_no)
            with_retry(
                lambda: page.goto(url, wait_until="domcontentloaded", timeout=25000),
                label=f"{adapter.site} list p{page_no}",
            )
            adapter.wait_list_ready(page)
            rows = adapter.iter_list(page, page_no)
            non_notice = [r for r in rows if not r.is_notice]
            if not non_notice:
                log.info("[%s] %d페이지 일반 게시글 없음 — 다음(최신 방향) 페이지로 이동", adapter.site, page_no)
                continue

            log.info("[%s] %d/%d페이지 탐색: %d건", adapter.site, page_no, last_page, len(non_notice))
            for row in reversed(non_notice):
                if limit > 0 and saved >= limit:
                    stop_all = True
                    break
                if row.posted_at and row.posted_at < cutoff:
                    skipped += 1
                    continue
                if row.locked:
                    skipped += 1
                    continue
                if not row.answered:
                    skipped += 1
                    continue
                if row.post_id in known_ids:
                    skipped += 1
                    continue

                dialog_msgs.clear()
                try:
                    detail = adapter.open_detail(page, row, dialog_msgs)
                    if detail.get("status") == "locked":
                        log.debug("[%s] skip locked %s (%s)", adapter.site, row.post_id, detail.get("reason", ""))
                        skipped += 1
                        continue
                    if not normalize_text(detail.get("answer_text")):
                        log.debug("[%s] skip unanswered %s (%s)", adapter.site, row.post_id, row.title)
                        skipped += 1
                        continue
                    upsert_post(conn, adapter.site, row, detail, status="ok")
                    known_ids.add(row.post_id)
                    saved += 1
                    log.info(
                        "[%s] 저장 (%d/%s): %s | %s",
                        adapter.site,
                        saved,
                        limit_label,
                        row.posted_at or row.author_date,
                        row.title[:40],
                    )
                except Exception as exc:  # noqa: BLE001
                    log.error("[%s] 본문 수집 실패 %s: %s", adapter.site, row.post_id, exc)
                    errors += 1
        update_crawl_state(conn, adapter.site, last_page)
    finally:
        context.close()

    return saved, skipped, errors


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="메가스터디(J&B · 배기범 AXIS) 통합과학 Q&A 크롤러")
    p.add_argument("--site", choices=["all", "megastudy", "megastudy_bgb"], default="all")
    p.add_argument("--days", type=int, default=365, help="최근 N일 이내 글만 수집 (기본 365)")
    p.add_argument("--limit", type=int, default=0, help="사이트당 최대 신규 수집 건수 (기본 0=전체)")
    p.add_argument("--max-pages", type=int, default=200, help="최대 탐색 페이지 수 (기본 200)")
    p.add_argument("--relogin", action="store_true", help="저장된 세션을 무시하고 재로그인")
    p.add_argument("--refresh-unanswered", action="store_true", help="답변이 비어 있던 기존 글 재수집")
    p.add_argument("--inspect", action="store_true", help="DOM/요청 구조 덤프 후 종료")
    p.add_argument(
        "--headless",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="헤드리스 실행 여부 (미지정 시 세션 존재 여부에 따라 자동 선택)",
    )
    return p.parse_args()


def main() -> None:
    args = parse_args()
    ensure_dirs()
    sites = ["megastudy", "megastudy_bgb"] if args.site == "all" else [args.site]
    needs_login_prompt = any(
        args.relogin
        or (ADAPTERS[s].requires_login and not auth_state_path(ADAPTERS[s].auth_key or s).exists())
        for s in sites
    )
    headless = (not needs_login_prompt) if args.headless is None else bool(args.headless)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless)
        try:
            if args.inspect:
                for s in sites:
                    inspect_site(browser, ADAPTERS[s], relogin=args.relogin)
                return

            conn = connect()
            try:
                for s in sites:
                    saved, skipped, errors = crawl_site(
                        browser=browser,
                        conn=conn,
                        adapter=ADAPTERS[s],
                        days=args.days,
                        limit=args.limit,
                        max_pages=args.max_pages,
                        relogin=args.relogin,
                        refresh_unanswered=args.refresh_unanswered,
                        headless=headless,
                    )
                    log.info("[%s] 완료 — 신규: %d, 건너뜀: %d, 오류: %d", s, saved, skipped, errors)
            finally:
                conn.close()
        finally:
            browser.close()


if __name__ == "__main__":
    main()
