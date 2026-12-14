import csv
import io
import json
from datetime import datetime
from typing import Any
from urllib.parse import quote, urlencode

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pathlib import Path

import os
import re
from starlette.concurrency import run_in_threadpool

from . import auth as auth_mod
from . import pdfpreview
from .db import get_conn, init_db
from .score_schema import SCORE_FIELDS, normalize_scores, ordered_score_rows
from .storage import DATA_DIR, ensure_dirs, probe_image_meta, save_image, save_pdf
from .tasks import (
    SampleNotFound,
    MAX_BULK_IDS,
    _unlink_data_files,
    delete_samples,
    delete_task,
    fetch_sample,
    fetch_task,
    filter_options,
    import_pdf_reports,
    import_photos,
    list_photos,
    list_tasks,
    media_url,
    reconcile_orphan_pdfs,
    task_key_of,
    update_samples,
    update_task_meta,
)

BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="SG PhotoHub", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


@app.on_event("startup")
def on_startup() -> None:
    ensure_dirs()
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    init_db()
    try:
        reconcile_orphan_pdfs()
    except Exception:
        pass
    auth_mod.harden_accounts()
    pdfpreview.warm_all_async()


def _parse_payload(raw: str) -> dict[str, Any]:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(400, f"payload JSON 无效: {exc}") from exc
    if not isinstance(data, dict):
        raise HTTPException(400, "payload 必须是 JSON 对象")
    return data


def _fetch_comparison(comparison_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM comparisons WHERE id = ?", (comparison_id,)
        ).fetchone()
        if not row:
            return None
        samples = conn.execute(
            """
            SELECT * FROM samples
            WHERE comparison_id = ?
            ORDER BY sort_order, id
            """,
            (comparison_id,),
        ).fetchall()
        # 同批导航：同 source_task 优先，否则按时间倒序全部
        source_task = (row["source_task_id"] if "source_task_id" in row.keys() else "") or ""
        if source_task:
            siblings = conn.execute(
                """
                SELECT id, title, screen_index FROM comparisons
                WHERE source_task_id = ?
                ORDER BY screen_index, id
                """,
                (source_task,),
            ).fetchall()
        else:
            siblings = conn.execute(
                """
                SELECT id, title, screen_index FROM comparisons
                WHERE IFNULL(source_task_id, '') = ''
                ORDER BY created_at DESC, id DESC
                """
            ).fetchall()


    comparison = dict(row)
    sample_list = []
    scores_list = []
    for s in samples:
        item = dict(s)
        item["scores"] = json.loads(item["scores"] or "{}")
        scores_list.append(item["scores"])
        sample_list.append(item)
    comparison["samples"] = sample_list
    comparison["score_rows"] = ordered_score_rows(scores_list)

    sibs = [dict(x) for x in siblings]
    ids = [x["id"] for x in sibs]
    try:
        pos = ids.index(comparison_id)
    except ValueError:
        pos = 0
        sibs = [{"id": comparison_id, "title": comparison.get("title", ""), "screen_index": 0}]
        ids = [comparison_id]
    comparison["siblings"] = sibs
    comparison["sibling_pos"] = pos
    comparison["sibling_total"] = len(ids)
    comparison["prev_id"] = ids[pos - 1] if pos > 0 else None
    comparison["next_id"] = ids[pos + 1] if pos + 1 < len(ids) else None
    return comparison


def _list_filter_options() -> dict[str, Any]:
    return filter_options()


def _parse_optional_float(raw: str | None) -> float | None:
    """表单会提交 min_overall= 空串，不能直接用 float | None。"""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError as exc:
        raise HTTPException(400, f"min_overall 无效: {raw}") from exc


def _sample_meta_from_payload(sample: dict[str, Any]) -> dict[str, str]:
    """对齐 PhotoComparer：platform / cameraPixel / ispPixel / lensVendor(+lensShape)。"""
    platform = (
        sample.get("platform")
        or sample.get("chip_model")
        or ""
    )
    camera = (
        sample.get("camera_pixels")
        or sample.get("cameraPixel")
        or sample.get("cameraPixels")
        or sample.get("sensor")
        or ""
    )
    isp = (
        sample.get("isp_pixels")
        or sample.get("ispPixel")
        or sample.get("ispPixels")
        or sample.get("isp")
        or sample.get("firmware")
        or ""
    )
    lens = (
        sample.get("lens_feature")
        or sample.get("lensVendor")
        or sample.get("lensFeature")
        or sample.get("lens")
        or ""
    )
    lens_shape = (sample.get("lensShape") or sample.get("lens_shape") or "").strip()
    if lens_shape:
        lens = f"{lens} · {lens_shape}".strip(" ·") if lens else lens_shape
    if not lens:
        lens = sample.get("device") or ""
    return {
        "platform": str(platform).strip(),
        "camera_pixels": str(camera).strip(),
        "isp_pixels": str(isp).strip(),
        "lens_feature": str(lens).strip(),
        "chip_model": str(sample.get("chip_model") or platform).strip(),
        "device": str(sample.get("device") or lens).strip(),
        "firmware": str(sample.get("firmware") or isp).strip(),
    }


def _normalize_pc_role(role: Any) -> str:
    """PhotoComparer 角色归一：reference/ours/rival/client。"""
    raw = str(role or "").strip().lower()
    mapping = {
        "reference": "reference",
        "ref": "reference",
        "baseline": "reference",
        "基准": "reference",
        "ours": "ours",
        "我们": "ours",
        "rival": "rival",
        "友商": "rival",
        "competitor": "rival",
        "client": "client",
        "客户": "client",
    }
    return mapping.get(raw, raw or "rival")


# ---------- 登录拦截：未登录不能看；只有管理员能改/删 ----------

_OPEN_PATHS = ("/login", "/api/auth/login", "/api/health", "/api/ready")


@app.middleware("http")
async def login_guard(request: Request, call_next):
    path = request.url.path
    if request.method == "OPTIONS" or path in _OPEN_PATHS or path.startswith("/static/"):
        return await call_next(request)
    # PhotoComparer 推送接口保持原样，不需要登录
    if request.method == "POST" and (
        path in ("/api/comparisons", "/api/reports/upload", "/api/photos/archive")
        or re.fullmatch(r"/api/tasks/[^/]+/pdf", path)
    ):
        return await call_next(request)
    user = _current_user(request)
    if not user:
        if path.startswith("/api/") or path.startswith("/media/"):
            return JSONResponse({"detail": "未登录"}, status_code=401)
        return RedirectResponse("/login", status_code=302)
    need = _needed_perm(request.method, path)
    if need and not auth_mod.role_perms(user["role"]).get(need):
        return JSONResponse({"detail": "没有权限：" + _PERM_NAMES.get(need, need)}, status_code=403)
    return await call_next(request)


_PERM_NAMES = {"export": "下载 / 导出", "import": "导入", "edit": "编辑", "delete": "删除", "manage": "账号管理"}


def _needed_perm(method: str, path: str) -> str | None:
    """这个请求需要哪项权限；None 表示登录即可。"""
    if method in ("GET", "HEAD"):
        if path == "/export.csv" or path.startswith("/media/reports/") or path.startswith("/pdfdownload/"):
            return "export"
        if path.startswith("/api/users") or path == "/api/perms":
            return "manage"
        return None
    if path in ("/api/auth/logout", "/api/auth/password"):
        return None
    if path.startswith("/api/users") or path in ("/api/perms", "/api/auth/switch"):
        return "manage"
    if method == "DELETE" or re.fullmatch(r"/tasks/[^/]+/delete", path):
        return "delete"
    if method == "PATCH":
        return "edit"
    if path in (
        "/api/photos/import",
        "/api/reports/import",
        "/api/reports/reconcile",
        "/api/reports/extract-pdf",
        "/api/reports/backfill-scores",
    ):
        return "import"
    return "manage"  # 其他写操作默认只给管理员


@app.get("/login", response_class=HTMLResponse)
def login_page() -> HTMLResponse:
    return HTMLResponse((TEMPLATES_DIR / "login.html").read_text(encoding="utf-8"))


@app.get("/pdfview/{name}")
async def pdf_view(name: str) -> FileResponse:
    """仅用于站内预览：大文件走栅格化压缩版。下载请用 /pdfdownload。"""
    src = pdfpreview._safe(name)
    if not src:
        raise HTTPException(404, "PDF 不存在")
    f = await run_in_threadpool(pdfpreview.ensure_preview, src)
    return FileResponse(
        f,
        media_type="application/pdf",
        headers={"Cache-Control": "private, max-age=120, must-revalidate"},
    )


@app.get("/pdfdownload/{name}")
async def pdf_download(name: str) -> FileResponse:
    """始终返回上传的 PDF 原件（绝不返回 .preview.pdf）。"""
    src = pdfpreview._safe(name)
    if not src:
        raise HTTPException(404, "PDF 不存在")
    # 下载名去掉 uuid 前缀，尽量还原用户文件名
    raw_name = src.name
    download_name = raw_name.split("_", 1)[-1] if "_" in raw_name else raw_name
    from urllib.parse import quote

    ascii_name = "report.pdf"
    utf8_name = quote(download_name)
    return FileResponse(
        src,
        media_type="application/pdf",
        filename=download_name,
        headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": (
                f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{utf8_name}'
            ),
        },
    )


@app.get("/pdfcover/{name}")
async def pdf_cover(name: str) -> FileResponse:
    src = pdfpreview._safe(name)
    if not src:
        raise HTTPException(404, "PDF 不存在")
    f = await run_in_threadpool(pdfpreview.ensure_cover, src)
    return FileResponse(
        f,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=3600, must-revalidate"},
    )


# ---------- Auth helpers ----------


def _session_token(request: Request) -> str | None:
    return request.cookies.get(auth_mod.SESSION_COOKIE)


def _current_user(request: Request) -> dict[str, Any] | None:
    return auth_mod.user_from_token(_session_token(request))


def _require_user(request: Request) -> dict[str, Any]:
    user = _current_user(request)
    if not user:
        raise HTTPException(401, "未登录")
    return user


def _require_manage(request: Request) -> dict[str, Any]:
    user = _require_user(request)
    if not auth_mod.PERM_MATRIX.get(user["role"], {}).get("manage"):
        raise HTTPException(403, "无权限管理用户")
    return user


def _set_session_cookie(resp: Response, token: str) -> None:
    resp.set_cookie(
        auth_mod.SESSION_COOKIE,
        token,
        httponly=True,
        samesite="lax",
        max_age=auth_mod.SESSION_DAYS * 86400,
        path="/",
    )


# ---------- API ----------


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/schema")
def schema() -> dict[str, Any]:
    return {
        "score_fields": SCORE_FIELDS,
        "user_roles": auth_mod.USER_ROLES,
        "perm_matrix": auth_mod.PERM_MATRIX,
    }


@app.get("/api/auth/me")
def api_auth_me(request: Request) -> dict[str, Any]:
    user = _current_user(request)
    return {
        "authenticated": bool(user),
        "user": user,
        "perms": auth_mod.role_perms(user["role"]) if user else {},
        "roles": auth_mod.USER_ROLES,
        "perm_matrix": auth_mod.PERM_MATRIX,
    }


@app.post("/api/auth/login")
async def api_auth_login(request: Request) -> JSONResponse:
    body = await _json_object(request)
    account = str(body.get("account") or "").strip()
    password = str(body.get("password") or "")
    try:
        user, token = auth_mod.login_user(account, password)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    resp = JSONResponse({"ok": True, "user": user})
    _set_session_cookie(resp, token)
    return resp


@app.post("/api/auth/register")
async def api_auth_register(request: Request) -> JSONResponse:
    # 不开放注册：账号只能由管理员在后台添加
    raise HTTPException(403, "不开放注册，请联系管理员添加账号")
    body = await _json_object(request)
    try:
        user = auth_mod.register_user(
            account=str(body.get("account") or ""),
            password=str(body.get("password") or ""),
            name=str(body.get("name") or ""),
            dept=str(body.get("dept") or ""),
            role="viewer",
        )
        # 注册后自动登录
        _, token = auth_mod.login_user(user["account"], str(body.get("password") or ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    resp = JSONResponse({"ok": True, "user": user})
    _set_session_cookie(resp, token)
    return resp


@app.post("/api/auth/logout")
def api_auth_logout(request: Request) -> JSONResponse:
    auth_mod.logout_token(_session_token(request))
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth_mod.SESSION_COOKIE, path="/")
    return resp


@app.post("/api/auth/switch")
async def api_auth_switch(request: Request) -> JSONResponse:
    """原型「以此身份登录」：管理员可切换到对应用户会话。"""
    actor = _require_user(request)
    if not auth_mod.PERM_MATRIX.get(actor["role"], {}).get("manage"):
        raise HTTPException(403, "仅管理员可切换身份")
    body = await _json_object(request)
    uid = body.get("uid") or body.get("user_id")
    if uid is None:
        raw = str(body.get("id") or "")
        if raw.upper().startswith("U"):
            try:
                uid = int(raw[1:])
            except ValueError:
                uid = None
    if uid is None and body.get("account"):
        found = auth_mod.get_user_by_account(str(body.get("account")))
        uid = found["uid"] if found else None
    if uid is None:
        raise HTTPException(400, "缺少用户 id")
    try:
        user, token = auth_mod.switch_user(int(uid))
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    resp = JSONResponse({"ok": True, "user": user})
    _set_session_cookie(resp, token)
    return resp


@app.get("/api/users")
def api_list_users(request: Request) -> dict[str, Any]:
    user = _require_manage(request)
    return {
        "items": auth_mod.list_users(),
        "roles": auth_mod.USER_ROLES,
        "perm_matrix": auth_mod.PERM_MATRIX,
        "erp": auth_mod.erp_config(),
        "me": user,
    }


@app.post("/api/users")
async def api_create_user(request: Request) -> dict[str, Any]:
    _require_manage(request)
    body = await _json_object(request)
    try:
        user = auth_mod.create_local_user(
            account=str(body.get("account") or ""),
            name=str(body.get("name") or ""),
            password=str(body.get("password") or ""),
            dept=str(body.get("dept") or ""),
            role=str(body.get("role") or "viewer"),
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "user": user}


@app.patch("/api/users/{user_id}")
async def api_patch_user(user_id: int, request: Request) -> dict[str, Any]:
    _require_manage(request)
    body = await _json_object(request)
    try:
        user = auth_mod.update_user(
            user_id,
            role=body.get("role"),
            status=body.get("status"),
            name=body.get("name"),
            dept=body.get("dept"),
            password=body.get("password"),
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"ok": True, "user": user}


@app.delete("/api/users/{user_id}")
def api_delete_user(user_id: int, request: Request) -> dict[str, Any]:
    me = _require_manage(request)
    try:
        auth_mod.delete_user(user_id, acting_id=me["uid"])
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"ok": True}


@app.get("/api/perms")
def api_get_perms() -> dict[str, Any]:
    return {
        "items": [{"key": k, "label": l} for k, l in auth_mod.PERM_ITEMS],
        "viewer": auth_mod.role_perms("viewer"),
        "admin": auth_mod.role_perms("admin"),
    }


@app.put("/api/perms")
async def api_set_perms(request: Request) -> dict[str, Any]:
    body = await _json_object(request)
    return {"ok": True, "viewer": auth_mod.set_viewer_perms(body.get("viewer") or {})}


@app.post("/api/auth/password")
async def api_change_my_password(request: Request) -> dict[str, Any]:
    me = _require_user(request)
    body = await _json_object(request)
    new = str(body.get("new") or body.get("password") or "")
    old_raw = body.get("old")
    old = str(old_raw) if old_raw not in (None, "") else None
    try:
        auth_mod.change_password(me["uid"], new, old=old)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True}


@app.get("/users")
def users_page() -> RedirectResponse:
    # 账号管理已移到首页右上角「用户权限设置」
    return RedirectResponse("/", status_code=302)


@app.post("/api/reports/{task_key}/generate")
def api_generate_report(task_key: str, force: bool = False) -> dict[str, Any]:
    """已停用：报告 PDF 只接受前端导入的外部文件，不再由系统自行生成。"""
    raise HTTPException(
        410,
        "报告 PDF 需通过「导入 PDF」上传外部文件，系统不再自动生成。"
        "请使用 POST /api/reports/import。",
    )


@app.get("/api/reports/{task_key}")
def api_get_report(task_key: str) -> dict[str, Any]:
    """报告详情：含 PDF 地址，供全屏预览 / 下载。"""
    items = list_tasks()
    item = next((t for t in items if t.get("task_key") == task_key or t.get("id") == task_key), None)
    if not item:
        # 直接查库兜底
        data = fetch_task(task_key)
        if not data:
            raise HTTPException(404, "报告不存在")
        with get_conn() as conn:
            row = conn.execute(
                """
                SELECT pdf_path, pdf_size, pdf_pages FROM comparisons
                WHERE source_task_id = ? OR (? LIKE 'solo-%' AND id = CAST(substr(?, 6) AS INTEGER))
                ORDER BY screen_index, id LIMIT 1
                """,
                (task_key, task_key, task_key),
            ).fetchone()
        pdf_path = (row["pdf_path"] if row else "") or ""
        pdf_pages = int((row["pdf_pages"] if row else 0) or 0)
        item = {
            "id": task_key,
            "task_key": task_key,
            "name": data.get("title") or task_key,
            "title": data.get("title") or task_key,
            "type": data.get("mode_label") or "",
            "mode": data.get("mode") or "",
            "mode_label": data.get("mode_label") or "",
            "date": (data.get("created_at") or "")[:10],
            "pages": pdf_pages or data.get("screen_count") or 0,
            "size": (row["pdf_size"] if row else "") or "—",
            "targets": " / ".join(b.get("vendor") or "" for b in data.get("brands") or []),
            "scenes": data.get("scene") or "",
            "photos": [],
            "concl": (data.get("notes") or "").strip() or "暂无结论摘要。",
            "url": f"/tasks/{task_key}",
            "pdf_path": pdf_path,
            "pdf_url": media_url(pdf_path) if pdf_path else "",
        }
    return item


@app.get("/api/filters")
def api_filters() -> dict[str, Any]:
    return _list_filter_options()


@app.get("/api/comparisons")
def api_list_comparisons(
    vendor: str | None = None,
    scene: str | None = None,
    lighting: str | None = None,
    q: str | None = None,
    min_overall: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    min_overall_f = _parse_optional_float(min_overall)
    sql = """
        SELECT c.*,
               (SELECT COUNT(*) FROM samples s WHERE s.comparison_id = c.id) AS sample_count,
               (SELECT GROUP_CONCAT(s.vendor, ', ') FROM samples s
                WHERE s.comparison_id = c.id ORDER BY s.sort_order, s.id) AS vendors
        FROM comparisons c
        WHERE 1=1
    """
    params: list[Any] = []

    if scene:
        sql += " AND c.scene = ?"
        params.append(scene)
    if lighting:
        sql += " AND c.lighting = ?"
        params.append(lighting)
    if q:
        sql += " AND (c.title LIKE ? OR c.notes LIKE ? OR c.environment LIKE ?)"
        like = f"%{q}%"
        params.extend([like, like, like])
    if vendor:
        sql += """
            AND EXISTS (
              SELECT 1 FROM samples s
              WHERE s.comparison_id = c.id AND s.vendor = ?
            )
        """
        params.append(vendor)
    if min_overall_f is not None:
        sql += """
            AND EXISTS (
              SELECT 1 FROM samples s
              WHERE s.comparison_id = c.id
                AND CAST(json_extract(s.scores, '$.overall') AS REAL) >= ?
            )
        """
        params.append(min_overall_f)

    sql += " ORDER BY c.created_at DESC, c.id DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])

    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
        for row in rows:
            thumbs = conn.execute(
                """
                SELECT vendor, thumb_path, image_path, scores
                FROM samples WHERE comparison_id = ?
                ORDER BY sort_order, id
                """,
                (row["id"],),
            ).fetchall()
            row["previews"] = [
                {
                    "vendor": t["vendor"],
                    "thumb_path": t["thumb_path"],
                    "image_path": t["image_path"],
                    "overall": json.loads(t["scores"] or "{}").get("overall"),
                }
                for t in thumbs
            ]

    return {"items": rows, "limit": limit, "offset": offset}


@app.get("/api/comparisons/{comparison_id}")
def api_get_comparison(comparison_id: int) -> dict[str, Any]:
    data = _fetch_comparison(comparison_id)
    if not data:
        raise HTTPException(404, "对比组不存在")
    return data


def _pdf_page_count(raw: bytes) -> int:
    try:
        import pymupdf as fitz

        return max(1, int(fitz.open(stream=raw, filetype="pdf").page_count))
    except Exception:
        return 1


def _attach_pdf_bytes(
    *,
    raw: bytes,
    filename: str,
    source_task_id: str,
    comparison_id: int | None,
) -> dict[str, Any]:
    """保存前端上传的 PDF，并挂到同一任务的所有屏（或单条 comparison）。"""
    name = (filename or "report.pdf").strip() or "report.pdf"
    if not name.lower().endswith(".pdf"):
        raise HTTPException(400, "pdf 必须是 .pdf 文件")
    if not raw:
        raise HTTPException(400, "pdf 文件为空")
    if len(raw) > 2 * 1024 * 1024 * 1024:
        raise HTTPException(400, "单个 PDF 不能超过 2GB")

    pdf_path, pdf_size = save_pdf(raw, name)
    pdf_pages = _pdf_page_count(raw)
    old_paths: list[str] = []

    with get_conn() as conn:
        if source_task_id:
            rows = conn.execute(
                "SELECT DISTINCT pdf_path FROM comparisons WHERE source_task_id = ?",
                (source_task_id,),
            ).fetchall()
            old_paths = [str(r["pdf_path"] or "") for r in rows if (r["pdf_path"] or "").strip()]
            cur = conn.execute(
                """
                UPDATE comparisons
                SET pdf_path = ?, pdf_size = ?, pdf_pages = ?
                WHERE source_task_id = ?
                """,
                (pdf_path, pdf_size, pdf_pages, source_task_id),
            )
            if cur.rowcount == 0:
                if comparison_id is not None:
                    conn.execute(
                        """
                        UPDATE comparisons
                        SET pdf_path = ?, pdf_size = ?, pdf_pages = ?
                        WHERE id = ?
                        """,
                        (pdf_path, pdf_size, pdf_pages, comparison_id),
                    )
                else:
                    raise HTTPException(404, "任务不存在，无法挂接 PDF")
        elif comparison_id is not None:
            row = conn.execute(
                "SELECT pdf_path FROM comparisons WHERE id = ?",
                (comparison_id,),
            ).fetchone()
            if row and (row["pdf_path"] or "").strip():
                old_paths.append(str(row["pdf_path"]))
            conn.execute(
                """
                UPDATE comparisons
                SET pdf_path = ?, pdf_size = ?, pdf_pages = ?
                WHERE id = ?
                """,
                (pdf_path, pdf_size, pdf_pages, comparison_id),
            )
        else:
            raise HTTPException(400, "缺少 source_task_id 或 comparison_id，无法挂接 PDF")
        conn.commit()

    stale = [p for p in dict.fromkeys(old_paths) if p and p != pdf_path]
    if stale:
        _unlink_data_files(stale)

    return {
        "pdf_path": pdf_path,
        "pdf_url": media_url(pdf_path),
        "pdf_size": pdf_size,
        "pdf_pages": pdf_pages,
        "pdf_name": name,
    }


@app.get("/api/ready")
def api_ready() -> dict[str, Any]:
    """PhotoComparer 对接探活。"""
    tasks = list_tasks()
    photos = list_photos()
    return {
        "ok": True,
        "service": "SG PhotoHub",
        "accepts": [
            "POST /api/reports/upload",
            "POST /api/photos/archive",
        ],
        "cors": "*",
        "task_count": len(tasks),
        "photo_count": len(photos),
        "note": "PDF 推送 / 非对比样张仓上传；后台保存入库",
    }


@app.post("/api/comparisons")
async def api_create_comparison(
    payload: str = Form(..., description="JSON 元数据"),
    files: list[UploadFile] = File(default=[]),
    pdf: UploadFile | None = File(default=None, description="可选：该任务的报告 PDF 原件"),
) -> dict[str, Any]:
    """
    PhotoComparer「上传到报告板」主入口：一屏一次。

    同一 source_task_id + screen_index 重复上传会覆盖该屏（可重试）。
    files 顺序与 samples[].image_index 对应。
    可选字段 pdf：前端生成的报告 PDF；同一 source_task_id 下各屏共享这份 PDF。
    """
    data = _parse_payload(payload)
    title = (data.get("title") or "").strip()
    if not title:
        raise HTTPException(400, "title 必填")

    samples_in = data.get("samples") or []
    if not isinstance(samples_in, list) or not samples_in:
        raise HTTPException(400, "samples 至少需要 1 条")

    file_bytes: list[tuple[str, bytes]] = []
    for f in files:
        content = await f.read()
        if content:
            file_bytes.append((f.filename or "image.jpg", content))
    if not file_bytes:
        raise HTTPException(400, "请随 samples 上传原图 files（PhotoComparer 推送必须带图）")

    pdf_raw: bytes | None = None
    pdf_name = "report.pdf"
    if pdf is not None:
        pdf_name = pdf.filename or "report.pdf"
        pdf_raw = await pdf.read()
        if not pdf_raw:
            pdf_raw = None

    scene = (data.get("scene") or "").strip()
    lighting = (data.get("lighting") or "").strip()
    environment = (data.get("environment") or "").strip()
    notes = (data.get("notes") or "").strip() or "由 PhotoComparer 上传"

    source = (data.get("source") or "photocomparer").strip() or "photocomparer"
    source_task_id = (data.get("source_task_id") or data.get("task_id") or "").strip()
    mode = (data.get("mode") or "").strip()
    if mode not in ("", "baseline", "arena"):
        mode = "arena" if mode != "baseline" else "baseline"
    ai_summary = (data.get("ai_summary") or "").strip()
    try:
        screen_index = int(data.get("screen_index", 0) or 0)
    except (TypeError, ValueError):
        screen_index = 0
    if screen_index < 0:
        screen_index = 0

    replaced = False
    with get_conn() as conn:
        comparison_id: int | None = None
        if source_task_id:
            old = conn.execute(
                """
                SELECT id FROM comparisons
                WHERE source_task_id = ? AND screen_index = ?
                ORDER BY id DESC LIMIT 1
                """,
                (source_task_id, screen_index),
            ).fetchone()
            if old:
                comparison_id = int(old["id"])
                old_files = conn.execute(
                    "SELECT image_path, thumb_path FROM samples WHERE comparison_id = ?",
                    (comparison_id,),
                ).fetchall()
                rels: list[str] = []
                for r in old_files:
                    if r["image_path"]:
                        rels.append(r["image_path"])
                    if r["thumb_path"]:
                        rels.append(r["thumb_path"])
                conn.execute("DELETE FROM samples WHERE comparison_id = ?", (comparison_id,))
                _unlink_data_files(list(dict.fromkeys(rels)))
                conn.execute(
                    """
                    UPDATE comparisons SET
                      title = ?, scene = ?, lighting = ?, environment = ?, notes = ?,
                      source = ?, mode = ?, ai_summary = ?
                    WHERE id = ?
                    """,
                    (
                        title,
                        scene,
                        lighting,
                        environment,
                        notes,
                        source,
                        mode,
                        ai_summary,
                        comparison_id,
                    ),
                )
                replaced = True

        if comparison_id is None:
            cur = conn.execute(
                """
                INSERT INTO comparisons (
                    title, scene, lighting, environment, notes,
                    source, source_task_id, screen_index, mode, ai_summary
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    title,
                    scene,
                    lighting,
                    environment,
                    notes,
                    source,
                    source_task_id,
                    screen_index,
                    mode,
                    ai_summary,
                ),
            )
            comparison_id = int(cur.lastrowid)

        sample_ids: list[int] = []
        for i, sample in enumerate(samples_in):
            if not isinstance(sample, dict):
                raise HTTPException(400, f"samples[{i}] 必须是对象")
            vendor = (sample.get("vendor") or sample.get("brand") or "").strip()
            if not vendor:
                raise HTTPException(400, f"samples[{i}].vendor 必填")

            idx = sample.get("image_index", i)
            try:
                idx = int(idx)
            except (TypeError, ValueError) as exc:
                raise HTTPException(400, f"samples[{i}].image_index 无效") from exc

            image_path = ""
            thumb_path = ""
            resolution = ""
            file_size = ""
            if 0 <= idx < len(file_bytes):
                name, content = file_bytes[idx]
                image_path, thumb_path = save_image(content, name)
                resolution, file_size = probe_image_meta(content)
            else:
                raise HTTPException(
                    400,
                    f"samples[{i}] 缺少对应图片（image_index={idx}，files 共 {len(file_bytes)} 个）",
                )

            scores = normalize_scores(sample.get("scores"))
            meta = _sample_meta_from_payload(sample)
            role = _normalize_pc_role(sample.get("role"))
            cur = conn.execute(
                """
                INSERT INTO samples (
                    comparison_id, vendor, chip_model, device, firmware,
                    scores, comment, image_path, thumb_path, sort_order,
                    role, file_name,
                    platform, camera_pixels, isp_pixels, lens_feature,
                    resolution, file_size
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    comparison_id,
                    vendor,
                    meta["chip_model"],
                    meta["device"],
                    meta["firmware"],
                    json.dumps(scores, ensure_ascii=False),
                    (sample.get("comment") or "").strip(),
                    image_path,
                    thumb_path,
                    i,
                    role,
                    (sample.get("file_name") or sample.get("fileName") or "").strip(),
                    meta["platform"],
                    meta["camera_pixels"],
                    meta["isp_pixels"],
                    meta["lens_feature"],
                    resolution,
                    file_size,
                ),
            )
            sample_ids.append(int(cur.lastrowid))
        conn.commit()

    key = source_task_id or f"solo-{comparison_id}"
    pdf_info: dict[str, Any] | None = None
    if pdf_raw is not None:
        pdf_info = _attach_pdf_bytes(
            raw=pdf_raw,
            filename=pdf_name,
            source_task_id=source_task_id,
            comparison_id=comparison_id,
        )

    task = fetch_task(key) or {}
    screens = task.get("screens") or []
    photo_count = sum(len(sc.get("samples") or []) for sc in screens) or len(sample_ids)
    out: dict[str, Any] = {
        "ok": True,
        "id": comparison_id,
        "task_key": key,
        "screen_index": screen_index,
        "replaced": replaced,
        "sample_ids": sample_ids,
        "photo_count": int(photo_count),
        "screen_count": int(task.get("screen_count") or len(screens) or 1),
        "url": f"/tasks/{key}",
        "hub_url": "/?module=reports",
        "pdf_url": (pdf_info or {}).get("pdf_url") or task.get("pdf_url") or "",
        "pdf_pages": (pdf_info or {}).get("pdf_pages") or task.get("pages") or 0,
        "pdf_size": (pdf_info or {}).get("pdf_size") or task.get("size") or "",
        "pdf_attached": bool(pdf_info),
    }
    return out


@app.post("/api/tasks/{task_key}/pdf")
async def api_attach_task_pdf(
    task_key: str,
    pdf: UploadFile = File(..., description="前端生成的报告 PDF 原件"),
) -> dict[str, Any]:
    """
    给已存在的对比任务单独挂接 / 覆盖报告 PDF。
    适合：先按屏 POST /api/comparisons 传图，前端生成 PDF 后再传一次。
    """
    key = (task_key or "").strip()
    if not key:
        raise HTTPException(400, "task_key 必填")
    task = fetch_task(key)
    if not task:
        raise HTTPException(404, "任务不存在，请先上传样张")

    raw = await pdf.read()
    if key.startswith("solo-"):
        try:
            cid = int(key.split("-", 1)[1])
        except ValueError as exc:
            raise HTTPException(400, "无效的 task_key") from exc
        info = _attach_pdf_bytes(
            raw=raw,
            filename=pdf.filename or "report.pdf",
            source_task_id="",
            comparison_id=cid,
        )
    else:
        info = _attach_pdf_bytes(
            raw=raw,
            filename=pdf.filename or "report.pdf",
            source_task_id=key,
            comparison_id=None,
        )

    return {
        "ok": True,
        "task_key": key,
        "url": f"/tasks/{key}",
        "hub_url": "/?module=reports",
        **info,
    }


def _filter_kwargs(
    vendor: str | None = None,
    mode: str | None = None,
    role: str | None = None,
    platform: str | None = None,
    camera_pixels: str | None = None,
    isp_pixels: str | None = None,
    lens_feature: str | None = None,
    q: str | None = None,
    min_overall: str | None = None,
) -> dict[str, Any]:
    return {
        "vendor": vendor or None,
        "mode": mode or None,
        "role": role or None,
        "platform": platform or None,
        "camera_pixels": camera_pixels or None,
        "isp_pixels": isp_pixels or None,
        "lens_feature": lens_feature or None,
        "q": q or None,
        "min_overall": _parse_optional_float(min_overall),
    }


@app.get("/api/tasks")
def api_list_tasks(
    vendor: str | None = None,
    mode: str | None = None,
    role: str | None = None,
    platform: str | None = None,
    camera_pixels: str | None = None,
    isp_pixels: str | None = None,
    lens_feature: str | None = None,
    q: str | None = None,
    min_overall: str | None = None,
) -> dict[str, Any]:
    items = list_tasks(
        **_filter_kwargs(
            vendor, mode, role, platform, camera_pixels, isp_pixels, lens_feature, q, min_overall
        )
    )
    return {"items": items}


@app.get("/api/photos")
def api_list_photos(
    vendor: str | None = None,
    mode: str | None = None,
    role: str | None = None,
    platform: str | None = None,
    camera_pixels: str | None = None,
    isp_pixels: str | None = None,
    lens_feature: str | None = None,
    q: str | None = None,
    min_overall: str | None = None,
) -> dict[str, Any]:
    items = list_photos(
        **_filter_kwargs(
            vendor, mode, role, platform, camera_pixels, isp_pixels, lens_feature, q, min_overall
        )
    )
    return {"items": items}


@app.get("/api/tasks/{task_key}")
def api_get_task(task_key: str) -> dict[str, Any]:
    data = fetch_task(task_key)
    if not data:
        raise HTTPException(404, "任务不存在")
    return data


async def _json_object(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except Exception as exc:
        raise HTTPException(400, "body 不是有效 JSON") from exc
    if not isinstance(body, dict):
        raise HTTPException(400, "body 必须是 JSON 对象")
    return body


@app.get("/api/samples/{sample_id}")
def api_get_sample(sample_id: int) -> dict[str, Any]:
    data = fetch_sample(sample_id)
    if not data:
        raise HTTPException(404, "样张不存在")
    return data


@app.patch("/api/samples/{sample_id}")
async def api_patch_sample(sample_id: int, request: Request) -> dict[str, Any]:
    changes = await _json_object(request)
    try:
        update_samples([sample_id], changes)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except SampleNotFound as exc:
        raise HTTPException(404, "样张不存在") from exc
    return {"updated": 1, **(fetch_sample(sample_id) or {})}


@app.patch("/api/samples")
async def api_patch_samples(request: Request) -> dict[str, Any]:
    body = await _json_object(request)
    extra = sorted(set(body) - {"sample_ids", "changes"})
    if extra:
        raise HTTPException(400, f"不支持的字段: {', '.join(extra)}")
    ids = body.get("sample_ids")
    if (
        not isinstance(ids, list)
        or not ids
        or any(not isinstance(i, int) or isinstance(i, bool) for i in ids)
    ):
        raise HTTPException(400, "sample_ids 必须是非空整数数组")
    if len(ids) > MAX_BULK_IDS:
        raise HTTPException(400, f"sample_ids 最多 {MAX_BULK_IDS} 个")
    try:
        n = update_samples(ids, body.get("changes"))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except SampleNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"updated": n, "sample_ids": list(dict.fromkeys(ids))}


@app.delete("/api/samples/{sample_id}")
def api_delete_sample(sample_id: int) -> dict[str, Any]:
    try:
        n = delete_samples([sample_id])
    except SampleNotFound as exc:
        raise HTTPException(404, "样张不存在") from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"deleted": n, "sample_ids": [sample_id]}


@app.delete("/api/samples")
async def api_delete_samples(request: Request) -> dict[str, Any]:
    body = await _json_object(request)
    extra = sorted(set(body) - {"sample_ids"})
    if extra:
        raise HTTPException(400, f"不支持的字段: {', '.join(extra)}")
    ids = body.get("sample_ids")
    if (
        not isinstance(ids, list)
        or not ids
        or any(not isinstance(i, int) or isinstance(i, bool) for i in ids)
    ):
        raise HTTPException(400, "sample_ids 必须是非空整数数组")
    if len(ids) > MAX_BULK_IDS:
        raise HTTPException(400, f"sample_ids 最多 {MAX_BULK_IDS} 个")
    try:
        n = delete_samples(ids)
    except SampleNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"deleted": n, "sample_ids": list(dict.fromkeys(ids))}


async def _read_photo_upload_files(files: list[UploadFile]) -> list[tuple[str, bytes]]:
    if not files:
        raise HTTPException(400, "请选择图片文件")
    if len(files) > 200:
        raise HTTPException(400, "单次最多导入 200 张")
    payload: list[tuple[str, bytes]] = []
    for f in files:
        name = f.filename or "image.jpg"
        raw = await f.read()
        if not raw:
            continue
        if len(raw) > 80 * 1024 * 1024:
            raise HTTPException(400, f"{name} 超过 80MB")
        payload.append((name, raw))
    if not payload:
        raise HTTPException(400, "没有有效图片内容")
    return payload


@app.post("/api/photos/import")
async def api_import_photos(
    files: list[UploadFile] = File(...),
    vendor: str = Form(""),
    role: str = Form("ours"),
    platform: str = Form(""),
    camera_pixels: str = Form(""),
    isp_pixels: str = Form(""),
    lens_feature: str = Form(""),
    shot_at: str = Form(""),
    scene_tag: str = Form(""),
    resolution: str = Form(""),
    comment: str = Form(""),
    kind: str = Form("compare"),
) -> dict[str, Any]:
    payload = await _read_photo_upload_files(files)
    try:
        items = import_photos(
            payload,
            vendor=vendor,
            role=role,
            platform=platform,
            camera_pixels=camera_pixels,
            isp_pixels=isp_pixels,
            lens_feature=lens_feature,
            shot_at=shot_at.replace("T", " "),
            scene_tag=scene_tag,
            resolution=resolution,
            comment=comment,
            kind=kind,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"imported": len(items), "items": items, "library": "archive" if (kind or "").lower() in ("archive", "solo", "library", "noncompare") else "compare"}


@app.post("/api/photos/archive")
async def api_archive_photos(
    files: list[UploadFile] = File(..., description="纯样张原图，可多张"),
    vendor: str = Form(""),
    role: str = Form("ours"),
    platform: str = Form(""),
    camera_pixels: str = Form(""),
    isp_pixels: str = Form(""),
    lens_feature: str = Form(""),
    shot_at: str = Form(""),
    scene_tag: str = Form(""),
    resolution: str = Form(""),
    comment: str = Form(""),
) -> dict[str, Any]:
    """后台专用：上传到非对比样张仓（不进报告库、不关联评测）。免登录，与 /api/reports/upload 同类。"""
    payload = await _read_photo_upload_files(files)
    try:
        items = import_photos(
            payload,
            vendor=vendor,
            role=role,
            platform=platform,
            camera_pixels=camera_pixels,
            isp_pixels=isp_pixels,
            lens_feature=lens_feature,
            shot_at=shot_at.replace("T", " "),
            scene_tag=scene_tag,
            resolution=resolution,
            comment=comment,
            kind="archive",
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {
        "imported": len(items),
        "items": items,
        "library": "archive",
        "note": "已写入非对比样张仓，不出现在报告管理",
    }


async def _ingest_uploaded_pdfs(files: list[UploadFile]) -> dict[str, Any]:
    """保存 PDF → 解析报告 → 抽出样张入库（样张自动关联该报告）。"""
    if not files:
        raise HTTPException(400, "请上传 PDF 文件（字段名 pdf 或 files）")
    if len(files) > 50:
        raise HTTPException(400, "单次最多上传 50 份 PDF")
    payload: list[tuple[str, bytes]] = []
    for f in files:
        name = f.filename or "report.pdf"
        if not name.lower().endswith(".pdf"):
            raise HTTPException(400, f"{name} 不是 PDF")
        raw = await f.read()
        if not raw:
            continue
        if len(raw) > 2 * 1024 * 1024 * 1024:
            raise HTTPException(400, f"{name} 超过 2GB")
        payload.append((name, raw))
    if not payload:
        raise HTTPException(400, "没有有效 PDF 内容")
    try:
        items = import_pdf_reports(payload)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    extracted = sum(1 for x in items if x.get("extracted"))
    attached = sum(1 for x in items if x.get("attached"))
    photo_count = sum(int(x.get("photo_count") or 0) for x in items)
    first = items[0] if items else {}
    return {
        "ok": True,
        "imported": len(items),
        "extracted": extracted,
        "attached": attached,
        "photo_count": photo_count,
        "task_key": first.get("task_key") or "",
        "pdf_url": first.get("pdf_url") or "",
        "url": f"/tasks/{first['task_key']}" if first.get("task_key") else "",
        "hub_url": "/?module=reports",
        "items": items,
    }


@app.post("/api/reports/upload")
async def api_upload_report_pdf(request: Request) -> dict[str, Any]:
    """
    前端一点按钮上传报告：只传 PDF。
    后台保存 PDF，解析报告里的对比页，抽出样张并关联到该报告。
    表单字段名用 pdf 或 files 均可（可多份）。
    """
    form = await request.form()
    uploaded: list[UploadFile] = []
    for key in ("pdf", "files", "file"):
        values = form.getlist(key)
        for item in values:
            if hasattr(item, "read") and hasattr(item, "filename"):
                uploaded.append(item)  # type: ignore[arg-type]
    # 去重（同对象重复 append 时）
    uniq: list[UploadFile] = []
    seen: set[int] = set()
    for f in uploaded:
        i = id(f)
        if i in seen:
            continue
        seen.add(i)
        uniq.append(f)
    return await _ingest_uploaded_pdfs(uniq)


@app.post("/api/reports/import")
async def api_import_reports(files: list[UploadFile] = File(...)) -> dict[str, Any]:
    """Hub 管理页「导入 PDF」；逻辑与 /api/reports/upload 相同。"""
    return await _ingest_uploaded_pdfs(list(files or []))


@app.post("/api/reports/reconcile")
def api_reconcile_reports() -> dict[str, Any]:
    """把仅 PDF 孤儿报告尽量挂回已有样张任务。"""
    return reconcile_orphan_pdfs()


@app.post("/api/reports/backfill-scores")
def api_backfill_scores(task_key: str | None = None) -> dict[str, Any]:
    """从已挂接的 PDF 回填维度分（不重抽图）。默认处理全部缺维度的 PDF 任务。"""
    from .pdf_import import backfill_dimension_scores_from_pdf
    from .storage import DATA_DIR

    results: list[dict[str, Any]] = []
    with get_conn() as conn:
        if task_key:
            rows = conn.execute(
                """
                SELECT DISTINCT source_task_id, pdf_path FROM comparisons
                WHERE source_task_id = ? AND IFNULL(pdf_path,'') != ''
                """,
                (task_key,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT DISTINCT c.source_task_id, c.pdf_path
                FROM comparisons c
                JOIN samples s ON s.comparison_id = c.id
                WHERE IFNULL(c.pdf_path,'') != ''
                GROUP BY c.source_task_id, c.pdf_path
                """
            ).fetchall()
        jobs = [(str(r["source_task_id"] or ""), str(r["pdf_path"] or "")) for r in rows]

    for sid, rel in jobs:
        if not rel:
            continue
        abs_path = DATA_DIR / rel
        info = backfill_dimension_scores_from_pdf(abs_path, source_task_id=sid or None)
        info["task_key"] = sid
        results.append(info)
    return {
        "ok": True,
        "jobs": len(results),
        "updated": sum(int(r.get("updated") or 0) for r in results),
        "items": results,
    }


@app.post("/api/reports/extract-pdf")
def api_extract_orphan_pdfs() -> dict[str, Any]:
    """扫描仅 PDF 孤儿报告，从文件里解析样张并建成可对比任务。"""
    from .pdf_import import materialize_extracted_report, parse_pdf_bytes
    from .storage import DATA_DIR

    done: list[dict[str, Any]] = []
    failed: list[dict[str, str]] = []
    with get_conn() as conn:
        orphans = conn.execute(
            """
            SELECT id, title, source_task_id, pdf_path, pdf_size, pdf_pages
            FROM comparisons
            WHERE source = 'photohub-pdf' AND IFNULL(pdf_path,'') != ''
            ORDER BY id
            """
        ).fetchall()
        rows = [dict(r) for r in orphans]
    for row in rows:
        oid = int(row["id"])
        with get_conn() as conn:
            n = int(
                conn.execute(
                    "SELECT COUNT(*) FROM samples WHERE comparison_id = ?", (oid,)
                ).fetchone()[0]
            )
        if n > 0:
            continue
        rel = (row.get("pdf_path") or "").strip()
        path = DATA_DIR / rel
        if not path.is_file():
            failed.append({"title": row.get("title") or "", "error": "文件不存在"})
            continue
        try:
            raw = path.read_bytes()
            extracted = parse_pdf_bytes(raw, row.get("title") or path.name)
            if not extracted or not extracted.screens:
                failed.append({"title": row.get("title") or "", "error": "未能解析出样张"})
                continue
            info = materialize_extracted_report(
                extracted,
                pdf_path=rel,
                pdf_size=row.get("pdf_size") or "",
                pdf_pages=int(row.get("pdf_pages") or 0),
            )
            # 删掉空壳孤儿
            with get_conn() as conn:
                conn.execute("DELETE FROM comparisons WHERE id = ?", (oid,))
                conn.commit()
            done.append(info)
        except Exception as exc:
            failed.append({"title": row.get("title") or "", "error": str(exc)})
    return {"extracted": len(done), "failed": failed, "items": done}


@app.delete("/api/comparisons/{comparison_id}")
def api_delete_comparison(comparison_id: int) -> dict[str, str]:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM comparisons WHERE id = ?", (comparison_id,))
        if cur.rowcount == 0:
            raise HTTPException(404, "对比组不存在")
        conn.commit()
    return {"status": "deleted"}


@app.patch("/api/tasks/{task_key}")
async def api_patch_task(task_key: str, request: Request) -> dict[str, Any]:
    changes = await _json_object(request)
    try:
        return update_task_meta(task_key, changes)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.delete("/api/tasks/{task_key}")
def api_delete_task(task_key: str) -> dict[str, Any]:
    try:
        result = delete_task(task_key)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"status": "deleted", **result}


# ---------- Web pages ----------


@app.get("/", response_class=HTMLResponse)
def page_index(request: Request) -> HTMLResponse:
    """SG PhotoHub 主界面（SPA，数据走 /api/*）。"""
    return templates.TemplateResponse("index.html", {"request": request})


def _csv_cell(value: Any) -> Any:
    if isinstance(value, (list, tuple)):
        value = " / ".join(str(v) for v in value)
    if value is None:
        return ""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value  # 防 Excel 公式注入
    return value


def _media_url(path: Any) -> str:
    p = str(path or "").strip().replace("\\", "/")
    if not p or p.startswith("/") or ".." in p.split("/") or ":" in p.split("/")[0]:
        return ""
    return f"/media/{p}"


_REPORT_COLUMNS = [
    ("task_key", "任务ID"), ("title", "标题"), ("mode_label", "模式"),
    ("created_at", "创建时间"), ("screen_count", "屏数"), ("brand_count", "品牌数"),
    ("photo_count", "图片数"), ("vendors", "厂商"), ("role_labels", "角色"),
    ("platforms", "平台"), ("camera_pixels", "Camera像素"), ("isp_pixels", "ISP像素"),
    ("lens_features", "镜头特征"), ("avg_overall", "平均总分"),
]
_PHOTO_COLUMNS = [
    ("task_key", "任务ID"), ("title", "标题"), ("mode_label", "模式"),
    ("screen_no", "屏号"), ("vendor", "厂商"), ("role_label", "角色"),
    ("file_name", "文件名"), ("platform", "平台"), ("camera_pixels", "Camera像素"),
    ("isp_pixels", "ISP像素"), ("lens_feature", "镜头特征"), ("overall", "总分"),
    ("created_at", "创建时间"), ("url", "页面链接"),
]


@app.get("/export.csv")
def export_csv(
    scope: str | None = None,
    vendor: str | None = None,
    mode: str | None = None,
    role: str | None = None,
    platform: str | None = None,
    camera_pixels: str | None = None,
    isp_pixels: str | None = None,
    lens_feature: str | None = None,
    q: str | None = None,
    min_overall: str | None = None,
) -> Response:
    scope_key = (scope or "reports").strip().lower()
    if scope_key not in ("reports", "photos"):
        scope_key = "reports"
    kwargs = _filter_kwargs(
        vendor, mode, role, platform, camera_pixels, isp_pixels, lens_feature, q, min_overall
    )
    if scope_key == "photos":
        items, columns = list_photos(**kwargs), _PHOTO_COLUMNS
        items = [{**it, "thumb_url": _media_url(it.get("thumb_path")),
                  "image_url": _media_url(it.get("image_path"))} for it in items]
        columns = columns + [("thumb_url", "缩略图URL"), ("image_url", "原图URL")]
        label = "单图"
    else:
        items, columns = list_tasks(**kwargs), _REPORT_COLUMNS
        label = "报告"
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow([h for _, h in columns])
    for it in items:
        writer.writerow([_csv_cell(it.get(k)) for k, _ in columns])
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    ascii_name = f"photo-compare-{scope_key}-{stamp}.csv"
    utf8_name = quote(f"照片对比-{label}-{stamp}.csv")
    return Response(
        content=("\ufeff" + buf.getvalue()).encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{utf8_name}'
        },
    )


@app.get("/tasks/{task_key}", response_class=HTMLResponse)
def page_task(request: Request, task_key: str) -> HTMLResponse:
    data = fetch_task(task_key)
    if not data:
        raise HTTPException(404, "任务不存在")
    return templates.TemplateResponse(
        "task.html",
        {
            "request": request,
            "task": data,
            "task_json": json.dumps(data, ensure_ascii=False),
            "score_fields": SCORE_FIELDS,
            "score_fields_json": json.dumps(SCORE_FIELDS, ensure_ascii=False),
        },
    )


@app.get("/comparisons/{comparison_id}", response_class=HTMLResponse)
def page_comparison(comparison_id: int) -> RedirectResponse:
    data = _fetch_comparison(comparison_id)
    if not data:
        raise HTTPException(404, "对比组不存在")
    key = task_key_of(data)
    return RedirectResponse(f"/tasks/{key}", status_code=302)


@app.post("/tasks/{task_key}/delete")
def page_delete_task(task_key: str) -> RedirectResponse:
    try:
        delete_task(task_key)
    except LookupError:
        pass
    return RedirectResponse("/", status_code=303)


class CachedStaticFiles(StaticFiles):
    """原图/缩略图可长期缓存；文件名含 uuid，更新即换路径。"""

    def file_response(self, full_path, stat_result, scope, status_code: int = 200):
        resp = super().file_response(full_path, stat_result, scope, status_code=status_code)
        resp.headers["Cache-Control"] = "public, max-age=604800, immutable"
        return resp


# Mount static after routes so /api and pages are not shadowed.
ensure_dirs()
STATIC_DIR.mkdir(parents=True, exist_ok=True)
DATA_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/media", CachedStaticFiles(directory=str(DATA_DIR)), name="media")
