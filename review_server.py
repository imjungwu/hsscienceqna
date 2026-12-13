"""사후 수동 검수/수정용 초경량 로컬 웹 서버 (Python 내장 http.server 기반)."""

from __future__ import annotations

import argparse
import html
import json
import os
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List
from urllib.parse import urlparse

import build_dashboard
from common import connect, get_logger, now_iso
from curriculum import QUESTION_TYPES, SUB_TO_MAJOR, curriculum_order_payload

log = get_logger("review_server")
WRITE_LOCK = threading.Lock()

SCIENCE_QTYPES = [q for q in QUESTION_TYPES if q != "단순 강의·교재 문의/기타"]
CURRICULUM_PAYLOAD = [c for c in curriculum_order_payload() if c["major_unit"] != "기타/미분류"]


def render_editor_html() -> str:
    curriculum_json = json.dumps(CURRICULUM_PAYLOAD, ensure_ascii=False).replace("</", "<\\/")
    qtypes_json = json.dumps(SCIENCE_QTYPES, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>통합과학 Q&A 수동 단원 수정기</title>
<style>
  :root {{
    --bg: #f6f8fb; --surface: #fff; --border: #e2e8f0;
    --text: #0f172a; --muted: #64748b; --primary: #2563eb; --danger: #dc2626;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Apple SD Gothic Neo", "Pretendard", sans-serif; background: var(--bg); color: var(--text); font-size: 14px; }}
  .wrap {{ max-width: 1280px; margin: 0 auto; padding: 20px; }}
  .top {{ display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; margin-bottom: 16px; }}
  h1 {{ margin: 0; font-size: 20px; }}
  .bar {{ display: grid; grid-template-columns: 160px 260px 1fr auto auto; gap: 10px; background: var(--surface); border: 1px solid var(--border); padding: 14px; border-radius: 12px; margin-bottom: 16px; }}
  select, input {{ height: 36px; border: 1px solid var(--border); border-radius: 8px; padding: 0 10px; font-size: 13px; background: #f8fafc; }}
  .btn {{ height: 36px; padding: 0 14px; border-radius: 8px; border: 1px solid var(--border); background: var(--surface); cursor: pointer; font-weight: 600; }}
  .btn.primary {{ background: var(--primary); color: #fff; border-color: var(--primary); }}
  .btn.danger {{ color: var(--danger); border-color: #fecaca; background: #fef2f2; }}
  .card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 14px; margin-bottom: 10px; }}
  .meta {{ display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-bottom: 8px; font-size: 12px; color: var(--muted); }}
  .badge {{ padding: 2px 8px; border-radius: 999px; background: #eff6ff; color: #1d4ed8; font-weight: 600; }}
  .badge.human {{ background: #dcfce7; color: #166534; }}
  .qa {{ display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin: 10px 0; }}
  .box {{ background: #f8fafc; border: 1px solid var(--border); border-radius: 8px; padding: 10px; white-space: pre-wrap; max-height: 200px; overflow: auto; font-size: 13px; }}
  .edit-row {{ display: grid; grid-template-columns: 260px 160px 240px 1fr auto auto; gap: 8px; align-items: center; }}
  .toast {{ position: fixed; bottom: 20px; right: 20px; background: #0f172a; color: #fff; padding: 10px 16px; border-radius: 8px; display: none; }}
  @media (max-width: 960px) {{ .bar, .edit-row, .qa {{ grid-template-columns: 1fr; }} }}
</style>
</head>
<body>
<div class="wrap">
  <div class="top">
    <h1>통합과학 Q&A 사후 단원 수정기 (1A~2P)</h1>
    <button class="btn primary" id="btn-rebuild">대시보드 HTML 재생성</button>
  </div>
  <div class="bar">
    <select id="f-site">
      <option value="all">전체 강사</option>
      <option value="megastudy">메가스터디 J&amp;B</option>
      <option value="megastudy_bgb">메가스터디 배기범</option>
    </select>
    <select id="f-sub"><option value="all">전체 중단원 (1A~2P)</option></select>
    <input id="f-kw" type="search" placeholder="제목·질문·답변·핵심개념·요약 검색..." />
    <button class="btn" id="btn-search">검색</button>
    <span id="cnt-label" style="align-self:center;color:var(--muted);font-size:13px;">0건</span>
  </div>
  <div id="list"></div>
  <div style="display:flex;justify-content:center;align-items:center;gap:10px;margin-top:14px;">
    <button class="btn" id="btn-prev" disabled>이전 페이지</button>
    <span id="page-label" style="font-size:13px;color:var(--muted);">1 / 1페이지</span>
    <button class="btn" id="btn-next" disabled>다음 페이지</button>
  </div>
</div>
<div class="toast" id="toast"></div>
<script>
const CURRICULUM = {curriculum_json};
const QTYPES = {qtypes_json};
const ALL_SUBS = CURRICULUM.flatMap(c => c.sub_units);

function esc(s) {{
  return String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}}

function toast(msg) {{
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.style.display = 'block';
  setTimeout(() => el.style.display = 'none', 2200);
}}

const fSub = document.getElementById('f-sub');
ALL_SUBS.forEach(s => {{
  const opt = document.createElement('option');
  opt.value = s; opt.textContent = s;
  fSub.appendChild(opt);
}});

let curPage = 1;
const PAGE_SIZE = 50;

async function loadList(resetPage = false) {{
  if (resetPage) curPage = 1;
  const site = document.getElementById('f-site').value;
  const sub = fSub.value;
  const kw = document.getElementById('f-kw').value.trim();
  const qs = new URLSearchParams({{ site, sub, kw, limit: String(PAGE_SIZE), page: String(curPage) }});
  const res = await fetch('/api/posts?' + qs.toString());
  const data = await res.json();
  const totalPages = Math.max(1, Math.ceil(data.total / PAGE_SIZE));
  if (curPage > totalPages) curPage = totalPages;
  document.getElementById('cnt-label').textContent = `표시 ${{data.items.length}}건 / 검색 ${{data.total}}건`;
  document.getElementById('page-label').textContent = `${{curPage}} / ${{totalPages}}페이지`;
  document.getElementById('btn-prev').disabled = curPage <= 1;
  document.getElementById('btn-next').disabled = curPage >= totalPages;
  const box = document.getElementById('list');
  box.innerHTML = data.items.map(r => {{
    const subOpts = ALL_SUBS.map(s => `<option value="${{esc(s)}}" ${{s === r.sub_unit ? 'selected' : ''}}>${{esc(s)}}</option>`).join('');
    const qtOpts = QTYPES.map(q => `<option value="${{esc(q)}}" ${{q === r.question_type ? 'selected' : ''}}>${{esc(q)}}</option>`).join('');
    return `
      <div class="card" data-site="${{esc(r.site)}}" data-id="${{esc(r.post_id)}}">
        <div class="meta">
          <span class="badge">${{esc(r.site)}}:${{esc(r.post_id)}}</span>
          <span>${{esc(r.posted_at || '')}}</span>
          <span>${{esc(r.title || '')}}</span>
          ${{r.source === 'human' ? '<span class="badge human">사람 수정됨</span>' : `<span class="badge">AI (${{esc(r.model || '')}})</span>`}}
        </div>
        <div class="qa">
          <div class="box"><strong>[질문]</strong>\\n${{esc(r.question_text)}}</div>
          <div class="box"><strong>[답변]</strong>\\n${{esc(r.answer_text)}}</div>
        </div>
        <div class="edit-row">
          <select class="in-sub">${{subOpts}}</select>
          <select class="in-qtype">${{qtOpts}}</select>
          <input class="in-concept" value="${{esc(r.core_concept)}}" placeholder="핵심 개념" />
          <input class="in-summary" value="${{esc(r.confusion_summary)}}" placeholder="1줄 요약" />
          <button class="btn primary btn-save">저장</button>
          <button class="btn danger btn-exclude">비과학 제외</button>
        </div>
      </div>
    `;
  }}).join('');
}}

document.getElementById('list').addEventListener('click', async (e) => {{
  const card = e.target.closest('.card');
  if (!card) return;
  const site = card.dataset.site;
  const post_id = card.dataset.id;
  if (e.target.classList.contains('btn-save')) {{
    const body = {{
      site, post_id,
      sub_unit: card.querySelector('.in-sub').value,
      question_type: card.querySelector('.in-qtype').value,
      core_concept: card.querySelector('.in-concept').value.trim(),
      confusion_summary: card.querySelector('.in-summary').value.trim(),
    }};
    const res = await fetch('/api/update', {{ method: 'POST', headers: {{'Content-Type': 'application/json'}}, body: JSON.stringify(body) }});
    if (res.ok) {{ toast('저장 완료 (source=human)'); loadList(); }} else {{ toast('저장 실패'); }}
  }} else if (e.target.classList.contains('btn-exclude')) {{
    if (!confirm('이 글을 비과학/행정 문의로 제외할까요?')) return;
    const res = await fetch('/api/exclude', {{ method: 'POST', headers: {{'Content-Type': 'application/json'}}, body: JSON.stringify({{ site, post_id }}) }});
    if (res.ok) {{ toast('제외 완료'); card.remove(); }} else {{ toast('제외 실패'); }}
  }}
}});

document.getElementById('btn-search').addEventListener('click', () => loadList(true));
document.getElementById('f-site').addEventListener('change', () => loadList(true));
fSub.addEventListener('change', () => loadList(true));
document.getElementById('f-kw').addEventListener('keydown', (e) => {{ if (e.key === 'Enter') loadList(true); }});
document.getElementById('btn-prev').addEventListener('click', () => {{ if (curPage > 1) {{ curPage--; loadList(); window.scrollTo(0, 0); }} }});
document.getElementById('btn-next').addEventListener('click', () => {{ curPage++; loadList(); window.scrollTo(0, 0); }});
document.getElementById('btn-rebuild').addEventListener('click', async () => {{
  const res = await fetch('/api/rebuild', {{ method: 'POST' }});
  const data = await res.json();
  toast(res.ok ? `대시보드 재생성 완료 (${{data.total}}건)` : '재생성 실패');
}});

loadList(true);
</script>
</body>
</html>"""


class ReviewHandler(BaseHTTPRequestHandler):
    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._send_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._send_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _read_json(self) -> Dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("Invalid Content-Length") from exc
        if length < 0 or length > 1_048_576:
            raise ValueError("Payload too large")
        body = self.rfile.read(length) if length > 0 else b"{}"
        parsed = json.loads(body.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("JSON body must be an object")
        return parsed

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        log.debug(format, *args)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/":
            if not build_dashboard.OUT_PATH.exists():
                with WRITE_LOCK:
                    if not build_dashboard.OUT_PATH.exists():
                        build_dashboard.build()
            raw = build_dashboard.OUT_PATH.read_bytes()
            self.send_response(200)
            self._send_cors_headers()
            self.send_header("X-Robots-Tag", "noindex, nofollow")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if parsed.path == "/editor":
            raw = render_editor_html().encode("utf-8")
            self.send_response(200)
            self._send_cors_headers()
            self.send_header("X-Robots-Tag", "noindex, nofollow")
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if parsed.path == "/api/health":
            self._send_json(200, {"ok": True})
            return

        if parsed.path == "/api/posts":
            from urllib.parse import parse_qs

            qs = parse_qs(parsed.query)
            site = qs.get("site", ["all"])[0]
            sub = qs.get("sub", ["all"])[0]
            kw = qs.get("kw", [""])[0].strip()
            try:
                limit = max(1, min(300, int(qs.get("limit", ["50"])[0])))
                page = max(1, int(qs.get("page", ["1"])[0]))
            except ValueError:
                self._send_json(400, {"error": "Invalid limit or page parameter"})
                return
            offset = (page - 1) * limit

            where = ["p.status = 'ok'", "p.site IN ('megastudy', 'megastudy_bgb')"]
            params: List[Any] = []
            if site != "all":
                where.append("p.site = ?")
                params.append(site)
            if sub != "all":
                where.append("c.sub_unit = ?")
                params.append(sub)
            if kw:
                like = f"%{kw}%"
                where.append(
                    "(p.title LIKE ? OR p.question_text LIKE ? OR p.answer_text LIKE ? OR c.core_concept LIKE ? OR c.confusion_summary LIKE ?)"
                )
                params.extend([like, like, like, like, like])

            where_sql = " AND ".join(where)
            conn = connect()
            try:
                total = conn.execute(
                    f"SELECT COUNT(*) FROM posts p INNER JOIN classifications c USING(site, post_id) WHERE {where_sql}",
                    params,
                ).fetchone()[0]
                rows = conn.execute(
                    f"""
                    SELECT p.site, p.post_id, p.posted_at, p.title, p.question_text, p.answer_text,
                           c.sub_unit, c.question_type, c.core_concept, c.confusion_summary, c.model, COALESCE(c.source, 'ai') AS source
                    FROM posts p
                    INNER JOIN classifications c USING(site, post_id)
                    WHERE {where_sql}
                    ORDER BY p.posted_at DESC, p.id DESC
                    LIMIT ? OFFSET ?
                    """,
                    [*params, limit, offset],
                ).fetchall()
                items = [dict(r) for r in rows]
            finally:
                conn.close()
            self._send_json(200, {"total": total, "page": page, "limit": limit, "items": items})
            return

        self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/update":
            try:
                data = self._read_json()
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"error": f"Invalid JSON: {exc}"})
                return
            site = str(data.get("site", ""))
            post_id = str(data.get("post_id", ""))
            sub_unit = str(data.get("sub_unit", ""))
            if sub_unit not in SUB_TO_MAJOR:
                self._send_json(400, {"error": f"Invalid sub_unit: {html.escape(sub_unit)}"})
                return
            subject, major_unit = SUB_TO_MAJOR[sub_unit]
            with WRITE_LOCK:
                conn = connect()
                try:
                    existing = conn.execute(
                        """
                        SELECT question_type, core_concept, confusion_summary
                        FROM classifications
                        WHERE site = ? AND post_id = ?
                        """,
                        (site, post_id),
                    ).fetchone()
                    if not existing:
                        self._send_json(404, {"error": "Post classification not found"})
                        return

                    qtype = data.get("question_type")
                    if qtype is None:
                        qtype_val = existing["question_type"] or "개념 이해"
                    else:
                        qtype_str = str(qtype)
                        qtype_val = qtype_str if qtype_str in SCIENCE_QTYPES else "개념 이해"

                    core_concept = (
                        existing["core_concept"] or ""
                        if "core_concept" not in data
                        else str(data.get("core_concept", "")).strip()
                    )
                    confusion_summary = (
                        existing["confusion_summary"] or ""
                        if "confusion_summary" not in data
                        else str(data.get("confusion_summary", "")).strip()
                    )

                    cur = conn.execute(
                        """
                        UPDATE classifications
                        SET subject = ?, major_unit = ?, sub_unit = ?,
                            question_type = ?, core_concept = ?, confusion_summary = ?,
                            source = 'human', classified_at = ?
                        WHERE site = ? AND post_id = ?
                        """,
                        (
                            subject,
                            major_unit,
                            sub_unit,
                            qtype_val,
                            core_concept,
                            confusion_summary,
                            now_iso(),
                            site,
                            post_id,
                        ),
                    )
                    conn.commit()
                finally:
                    conn.close()
                if cur.rowcount == 0:
                    self._send_json(404, {"error": "Post classification not found"})
                    return
                build_dashboard.build()
            self._send_json(
                200,
                {
                    "ok": True,
                    "subject": subject,
                    "major_unit": major_unit,
                    "sub_unit": sub_unit,
                },
            )
            return

        if parsed.path == "/api/exclude":
            try:
                data = self._read_json()
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"error": f"Invalid JSON: {exc}"})
                return
            site = str(data.get("site", ""))
            post_id = str(data.get("post_id", ""))
            with WRITE_LOCK:
                conn = connect()
                try:
                    conn.execute("DELETE FROM classifications WHERE site = ? AND post_id = ?", (site, post_id))
                    cur = conn.execute(
                        "UPDATE posts SET status = 'excluded', updated_at = ? WHERE site = ? AND post_id = ?",
                        (now_iso(), site, post_id),
                    )
                    conn.commit()
                finally:
                    conn.close()
                if cur.rowcount == 0:
                    self._send_json(404, {"error": "Post not found"})
                    return
                build_dashboard.build()
            self._send_json(200, {"ok": True})
            return

        if parsed.path == "/api/rebuild":
            with WRITE_LOCK:
                out_path = build_dashboard.build()
                cnt = len(build_dashboard.load_records())
            self._send_json(200, {"ok": True, "path": str(out_path), "total": cnt})
            return

        self._send_json(404, {"error": "Not found"})


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="통합과학 Q&A 사후 수동 단원 수정 로컬/NAS 서버")
    p.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"), help="바인드 호스트 (NAS/외부 접속: 0.0.0.0)")
    p.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8766")), help="서버 포트 (기본 8766)")
    p.add_argument("--no-open", action="store_true", help="브라우저 자동 열기 비활성화")
    return p.parse_args()


def main() -> None:
    args = parse_args()
    server = ThreadingHTTPServer((args.host, args.port), ReviewHandler)
    display_host = "127.0.0.1" if args.host == "0.0.0.0" else args.host
    url = f"http://{display_host}:{args.port}/"
    log.info("대시보드/수정 서버 실행 중: http://%s:%d/ (종료: Ctrl+C)", args.host, args.port)
    if not args.no_open and args.host != "0.0.0.0":
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("서버 종료")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
