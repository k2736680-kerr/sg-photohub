"""按「对比任务」聚合（对齐 PhotoComparer / 导出 PDF 的任务结构）。"""
from __future__ import annotations

import json
import re
from typing import Any

from .db import get_conn
from .score_schema import SCORE_FIELDS, mode_label, ordered_score_rows, role_label

DIM_KEYS = [f["key"] for f in SCORE_FIELDS if f["key"] != "overall"]

BRAND_META_KEYS = ("platform", "camera_pixels", "isp_pixels", "lens_feature")

_SCREEN_SUFFIX_RE = re.compile(r"\s*·\s*第\d+屏.*$")


def task_display_title(raw: str | None, fallback: str = "") -> str:
    """去掉「· 第N屏」后缀，保留中间对比说明（勿只取第一个 · 分段）。"""
    title = (raw or "").strip()
    if not title:
        return fallback
    title = _SCREEN_SUFFIX_RE.sub("", title).strip(" ·") or title
    if "第" in title and "屏" in title:
        title = title.split("第")[0].strip(" ·") or title
    return title or fallback


def sample_brand_meta(sample: dict[str, Any]) -> dict[str, str]:
    """统一取出品牌硬件字段（兼容旧 chip_model/device）。"""
    platform = (sample.get("platform") or sample.get("chip_model") or "").strip()
    camera = (sample.get("camera_pixels") or "").strip()
    isp = (sample.get("isp_pixels") or sample.get("firmware") or "").strip()
    lens = (sample.get("lens_feature") or sample.get("device") or "").strip()
    return {
        "platform": platform,
        "camera_pixels": camera,
        "isp_pixels": isp,
        "lens_feature": lens,
    }


def brand_spec_line(meta: dict[str, Any]) -> str:
    bits = [
        meta.get("platform") or "",
        meta.get("camera_pixels") or "",
        meta.get("isp_pixels") or "",
        meta.get("lens_feature") or "",
    ]
    return " · ".join(b for b in bits if b)


def build_report_summary(screens: list[dict[str, Any]], brands: list[dict[str, Any]]) -> dict[str, Any]:
    """对齐导出报告末页：品牌均分、胜负、维度均分与领先项。"""
    vendors = [b["vendor"] for b in brands]
    brand_stats = []
    for vendor in vendors:
        overalls = []
        wins = ties = losses = 0
        for sc in screens:
            samples = sc.get("samples") or []
            mine = next((s for s in samples if s["vendor"] == vendor), None)
            ov = (mine or {}).get("scores", {}).get("overall")
            others = [
                s["scores"].get("overall")
                for s in samples
                if s["vendor"] != vendor and isinstance(s.get("scores", {}).get("overall"), (int, float))
            ]
            if isinstance(ov, (int, float)):
                overalls.append(float(ov))
                if others:
                    best_other = max(others)
                    if ov > best_other + 0.05:
                        wins += 1
                    elif ov < best_other - 0.05:
                        losses += 1
                    else:
                        ties += 1
        avg = round(sum(overalls) / len(overalls), 1) if overalls else None
        brand_stats.append(
            {
                "vendor": vendor,
                "role": next((b.get("role") for b in brands if b["vendor"] == vendor), ""),
                "role_label": next((b.get("role_label") for b in brands if b["vendor"] == vendor), ""),
                "avg_overall": avg,
                "wins": wins,
                "ties": ties,
                "losses": losses,
                "screens": len(overalls),
            }
        )

    dim_rows = []
    for key in DIM_KEYS:
        field = next((f for f in SCORE_FIELDS if f["key"] == key), None)
        values = {}
        for vendor in vendors:
            nums = []
            for sc in screens:
                for s in sc.get("samples") or []:
                    if s["vendor"] != vendor:
                        continue
                    v = s.get("scores", {}).get(key)
                    if isinstance(v, (int, float)):
                        nums.append(float(v))
            values[vendor] = round(sum(nums) / len(nums), 1) if nums else None
        numeric = [(v, n) for v, n in values.items() if isinstance(n, (int, float))]
        best = max(numeric, key=lambda x: x[1])[0] if numeric else None
        dim_rows.append(
            {
                "key": key,
                "label": field["label"] if field else key,
                "values": values,
                "best": best,
            }
        )

    ranked = sorted(
        [b for b in brand_stats if b["avg_overall"] is not None],
        key=lambda x: x["avg_overall"],
        reverse=True,
    )
    leader = ranked[0] if ranked else None
    return {
        "brand_stats": brand_stats,
        "dim_rows": dim_rows,
        "leader": leader,
        "screen_count": len(screens),
    }


def task_key_of(row: dict[str, Any]) -> str:
    st = (row.get("source_task_id") or "").strip()
    if st:
        return st
    return f"solo-{row['id']}"


def _hydrate_comparison(conn, row) -> dict[str, Any]:
    c = dict(row)
    samples = conn.execute(
        """
        SELECT * FROM samples
        WHERE comparison_id = ?
        ORDER BY sort_order, id
        """,
        (c["id"],),
    ).fetchall()
    sample_list = []
    scores_list = []
    for s in samples:
        item = dict(s)
        item["scores"] = json.loads(item["scores"] or "{}")
        scores_list.append(item["scores"])
        sample_list.append(item)
    c["samples"] = sample_list
    c["score_rows"] = ordered_score_rows(scores_list)
    # 本屏最高综合
    overalls = [
        (s["vendor"], s["scores"].get("overall"))
        for s in sample_list
        if isinstance(s["scores"].get("overall"), (int, float))
    ]
    if overalls:
        best = max(overalls, key=lambda x: x[1])
        bits = [f"{v} {o:.1f}" + ("（最高）" if v == best[0] else "") for v, o in overalls]
        c["screen_summary"] = "本屏综合：" + " · ".join(bits)
    else:
        c["screen_summary"] = ""
    return c


def list_tasks(
    vendor: str | None = None,
    mode: str | None = None,
    role: str | None = None,
    platform: str | None = None,
    camera_pixels: str | None = None,
    isp_pixels: str | None = None,
    lens_feature: str | None = None,
    q: str | None = None,
    min_overall: float | None = None,
) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM comparisons ORDER BY created_at DESC, id DESC"
        ).fetchall()]

        # 先按任务聚合
        buckets: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            key = task_key_of(row)
            buckets.setdefault(key, []).append(row)

        tasks: list[dict[str, Any]] = []
        for key, comps in buckets.items():
            comps_sorted = sorted(
                comps, key=lambda c: (c.get("screen_index") or 0, c["id"])
            )
            first = comps_sorted[0]
            # 非对比样张仓不进报告库
            if (first.get("source") or "") == "photo-archive":
                continue
            vendors: list[str] = []
            roles: list[str] = []
            platforms: list[str] = []
            cameras: list[str] = []
            isps: list[str] = []
            lenses: list[str] = []
            previews: list[dict[str, Any]] = []
            overalls: list[float] = []
            sample_ids: list[int] = []
            for c in comps_sorted:
                samples = conn.execute(
                    """
                    SELECT id, vendor, role, thumb_path, image_path, scores,
                           platform, camera_pixels, isp_pixels, lens_feature,
                           chip_model, device, firmware
                    FROM samples WHERE comparison_id = ?
                    ORDER BY sort_order, id
                    """,
                    (c["id"],),
                ).fetchall()
                for s in samples:
                    sample_ids.append(int(s["id"]))
                    meta = sample_brand_meta(dict(s))
                    if s["vendor"] and s["vendor"] not in vendors:
                        vendors.append(s["vendor"])
                    if s["role"] and s["role"] not in roles:
                        roles.append(s["role"])
                    for bucket, val in (
                        (platforms, meta["platform"]),
                        (cameras, meta["camera_pixels"]),
                        (isps, meta["isp_pixels"]),
                        (lenses, meta["lens_feature"]),
                    ):
                        if val and val not in bucket:
                            bucket.append(val)
                    sc = json.loads(s["scores"] or "{}")
                    ov = sc.get("overall")
                    if isinstance(ov, (int, float)):
                        overalls.append(float(ov))
                if not previews and samples:
                    previews = [
                        {
                            "vendor": s["vendor"],
                            "role": s["role"],
                            "thumb_path": s["thumb_path"],
                            "thumb_url": media_url(s["thumb_path"]),
                            "overall": json.loads(s["scores"] or "{}").get("overall"),
                            **sample_brand_meta(dict(s)),
                        }
                        for s in samples
                    ]

            title = task_display_title(first.get("title"), key)

            task_mode = first.get("mode") or ""
            photo_count = 0
            for c in comps_sorted:
                n = conn.execute(
                    "SELECT COUNT(*) FROM samples WHERE comparison_id = ?",
                    (c["id"],),
                ).fetchone()[0]
                photo_count += int(n)

            created = first.get("created_at") or ""
            pdf_path = first.get("pdf_path") or ""
            pdf_size = first.get("pdf_size") or ""
            pdf_pages = int(first.get("pdf_pages") or 0)
            screen_count = len(comps_sorted)
            task = {
                "id": key,
                "task_key": key,
                "title": title,
                "name": title if str(title).lower().endswith(".pdf") else (f"{title}.pdf" if title else f"{key}.pdf"),
                "mode": task_mode,
                "mode_label": mode_label(task_mode),
                "type": mode_label(task_mode) if task_mode else ("仅 PDF" if (pdf_path and photo_count == 0) else "未标注方向"),
                "source": first.get("source") or "",
                "orphan_pdf": bool(pdf_path and photo_count == 0),
                "scene": first.get("scene") or "",
                "scenes": first.get("scene") or "",
                "lighting": first.get("lighting") or "",
                "created_at": created,
                "date": (created or "")[:10],
                "screen_count": screen_count,
                "pages": pdf_pages or screen_count,
                "brand_count": len(vendors),
                "photo_count": photo_count,
                "vendors": vendors,
                "targets": " / ".join(vendors) if vendors else "",
                "roles": roles,
                "role_labels": [role_label(r) for r in roles],
                "platforms": platforms,
                "camera_pixels": cameras,
                "isp_pixels": isps,
                "lens_features": lenses,
                "photos": sample_ids,
                "concl": (first.get("ai_summary") or first.get("notes") or "").strip(),
                "size": pdf_size or "—",
                "pdf_path": pdf_path,
                "pdf_url": media_url(pdf_path) if pdf_path else "",
                "previews": [
                    {**p, "role_label": role_label(p.get("role"))} for p in previews
                ],
                "avg_overall": round(sum(overalls) / len(overalls), 1) if overalls else None,
                "entry_id": comps_sorted[0]["id"],
                "url": f"/tasks/{key}",
            }

            if vendor and vendor not in vendors:
                continue
            if mode and (task["mode"] or "") != mode:
                continue
            if role and role not in roles:
                continue
            if platform and platform not in platforms:
                continue
            if camera_pixels and camera_pixels not in cameras:
                continue
            if isp_pixels and isp_pixels not in isps:
                continue
            if lens_feature and lens_feature not in lenses:
                continue
            if q:
                blob = " ".join(
                    [
                        task["title"],
                        task["scene"],
                        task["lighting"],
                        " ".join(vendors),
                        " ".join(platforms),
                        " ".join(cameras),
                        " ".join(isps),
                        " ".join(lenses),
                        first.get("notes") or "",
                        first.get("ai_summary") or "",
                    ]
                )
                if q.lower() not in blob.lower():
                    continue
            if min_overall is not None:
                if task["avg_overall"] is None or task["avg_overall"] < min_overall:
                    continue
            tasks.append(task)

        return tasks


def fetch_task(task_key: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        if task_key.startswith("solo-"):
            try:
                cid = int(task_key.split("-", 1)[1])
            except ValueError:
                return None
            rows = conn.execute(
                "SELECT * FROM comparisons WHERE id = ?", (cid,)
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT * FROM comparisons
                WHERE source_task_id = ?
                ORDER BY screen_index, id
                """,
                (task_key,),
            ).fetchall()
        if not rows:
            return None

        screens = [_hydrate_comparison(conn, r) for r in rows]
        first = screens[0]
        brands = []
        seen = set()
        for sc in screens:
            for s in sc["samples"]:
                if s["vendor"] not in seen:
                    seen.add(s["vendor"])
                    meta = sample_brand_meta(s)
                    brands.append(
                        {
                            "vendor": s["vendor"],
                            "role": s.get("role") or "",
                            "role_label": role_label(s.get("role")),
                            "chip_model": s.get("chip_model") or "",
                            "device": s.get("device") or "",
                            **meta,
                            "spec": brand_spec_line(meta),
                        }
                    )

        title = task_display_title(first.get("title"), task_key)

        mode = first.get("mode") or ""
        # 给前端渲染用：每屏样本补角色中文
        for sc in screens:
            for s in sc["samples"]:
                s["role_label"] = role_label(s.get("role"))

        return {
            "task_key": task_key,
            "title": title,
            "mode": mode,
            "mode_label": mode_label(mode),
            "scene": first.get("scene") or "",
            "lighting": first.get("lighting") or "",
            "notes": first.get("notes") or "",
            "created_at": first.get("created_at") or "",
            "brands": brands,
            "screen_count": len(screens),
            "brand_count": len(brands),
            "screens": screens,
            "report": build_report_summary(screens, brands),
        }


def _distinct_sample_col(conn, col: str) -> list[str]:
    return [
        r[0]
        for r in conn.execute(
            f"SELECT DISTINCT {col} FROM samples WHERE IFNULL({col},'') != '' ORDER BY {col}"
        ).fetchall()
    ]


def list_photos(
    vendor: str | None = None,
    mode: str | None = None,
    role: str | None = None,
    platform: str | None = None,
    camera_pixels: str | None = None,
    isp_pixels: str | None = None,
    lens_feature: str | None = None,
    q: str | None = None,
    min_overall: float | None = None,
) -> list[dict[str, Any]]:
    """按单张样图筛选（报告内图片模式）。"""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT
              s.id AS sample_id,
              s.vendor,
              s.role,
              s.thumb_path,
              s.image_path,
              s.file_name,
              s.scores,
              s.comment,
              s.platform,
              s.camera_pixels,
              s.isp_pixels,
              s.lens_feature,
              s.chip_model,
              s.device,
              s.firmware,
              s.shot_at,
              s.resolution,
              s.file_size,
              s.scene_tag,
              c.id AS comparison_id,
              c.title,
              c.mode,
              c.scene,
              c.lighting,
              c.notes,
              c.ai_summary,
              c.source_task_id,
              c.source,
              c.screen_index,
              c.created_at
            FROM samples s
            JOIN comparisons c ON c.id = s.comparison_id
            ORDER BY c.created_at DESC, c.screen_index, s.sort_order, s.id
            """
        ).fetchall()

        items: list[dict[str, Any]] = []
        for row in rows:
            r = dict(row)
            meta = sample_brand_meta(r)
            scores = json.loads(r.get("scores") or "{}")
            overall = scores.get("overall")
            overall_f = float(overall) if isinstance(overall, (int, float)) else None
            is_archive = (r.get("source") or "") == "photo-archive"
            task_key = task_key_of(
                {
                    "source_task_id": r.get("source_task_id"),
                    "id": r.get("comparison_id"),
                }
            )
            title = task_display_title(r.get("title"), task_key)

            role_raw = r.get("role") or ""
            role_norm = normalize_role(role_raw)
            if vendor and r.get("vendor") != vendor:
                continue
            if mode and (r.get("mode") or "") != mode:
                continue
            # 兼容前端 ref / 库内 reference
            if role:
                want = normalize_role(role)
                if role_norm != want and hub_role(role_raw) != hub_role(role):
                    continue
            if platform and meta["platform"] != platform:
                continue
            if camera_pixels and meta["camera_pixels"] != camera_pixels:
                continue
            if isp_pixels and meta["isp_pixels"] != isp_pixels:
                continue
            if lens_feature and meta["lens_feature"] != lens_feature:
                continue
            if min_overall is not None:
                if overall_f is None or overall_f < min_overall:
                    continue
            scene_tag = (r.get("scene_tag") or r.get("scene") or "").strip()
            if q:
                blob = " ".join(
                    [
                        title,
                        r.get("vendor") or "",
                        r.get("file_name") or "",
                        r.get("scene") or "",
                        scene_tag,
                        r.get("lighting") or "",
                        r.get("notes") or "",
                        r.get("ai_summary") or "",
                        r.get("comment") or "",
                        meta["platform"],
                        meta["camera_pixels"],
                        meta["isp_pixels"],
                        meta["lens_feature"],
                    ]
                )
                if q.lower() not in blob.lower():
                    continue

            screen_index = int(r.get("screen_index") or 0)
            shot_at = (r.get("shot_at") or "").strip() or (r.get("created_at") or "")
            items.append(
                {
                    "id": r["sample_id"],
                    "sample_id": r["sample_id"],
                    "comparison_id": r["comparison_id"],
                    "task_key": "" if is_archive else task_key,
                    "title": title,
                    "mode": r.get("mode") or "",
                    "mode_label": mode_label(r.get("mode") or ""),
                    "screen_index": screen_index,
                    "screen_no": screen_index + 1,
                    "vendor": r.get("vendor") or "",
                    "brand": r.get("vendor") or "",
                    "role": hub_role(role_raw),
                    "role_raw": role_norm,
                    "role_label": role_label(role_raw),
                    "library": "archive" if is_archive else "compare",
                    "thumb_path": r.get("thumb_path") or "",
                    "image_path": r.get("image_path") or "",
                    "thumb_url": media_url(r.get("thumb_path")),
                    "image_url": media_url(r.get("image_path")),
                    "file_name": r.get("file_name") or "",
                    "name": r.get("file_name") or f"sample-{r['sample_id']}",
                    "overall": overall_f,
                    "created_at": r.get("created_at") or "",
                    "shot_at": shot_at,
                    "shot": shot_at,
                    "resolution": r.get("resolution") or "",
                    "res": r.get("resolution") or "",
                    "file_size": r.get("file_size") or "",
                    "size": r.get("file_size") or "",
                    "scene": scene_tag,
                    "scene_tag": scene_tag,
                    "note": r.get("comment") or "",
                    "comment": r.get("comment") or "",
                    "report": "" if is_archive else task_key,
                    "cam": meta["camera_pixels"],
                    "isp": meta["isp_pixels"],
                    "lens": meta["lens_feature"],
                    **meta,
                    "spec": brand_spec_line(meta),
                    "url": "" if is_archive else f"/tasks/{task_key}?i={screen_index}",
                    "src": media_url(r.get("thumb_path")) or media_url(r.get("image_path")),
                }
            )
        return items


def filter_options() -> dict[str, list]:
    """筛选项与建任务表单对齐：品牌/平台/像素/ISP/镜头，来自已入库数据。"""
    with get_conn() as conn:
        vendors = _distinct_sample_col(conn, "vendor")
        platforms = _distinct_sample_col(conn, "platform")
        cameras = _distinct_sample_col(conn, "camera_pixels")
        isps = _distinct_sample_col(conn, "isp_pixels")
        lenses = _distinct_sample_col(conn, "lens_feature")
        # 兼容旧数据：chip_model / device / firmware 也曾塞过信息
        for extra in _distinct_sample_col(conn, "chip_model"):
            if extra not in platforms:
                platforms.append(extra)
        for extra in _distinct_sample_col(conn, "firmware"):
            if extra not in isps:
                isps.append(extra)
        for extra in _distinct_sample_col(conn, "device"):
            if extra not in lenses:
                lenses.append(extra)
        roles = _distinct_sample_col(conn, "role")
        modes = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT mode FROM comparisons WHERE IFNULL(mode,'') != '' ORDER BY mode"
            ).fetchall()
        ]
    return {
        "vendors": vendors,
        "platforms": platforms,
        "camera_pixels": cameras,
        "isp_pixels": isps,
        "lens_features": lenses,
        "roles": [{"value": r, "label": role_label(r)} for r in roles],
        "modes": [{"value": m, "label": mode_label(m)} for m in modes],
    }


# ---------- 样张详情与编辑 ----------

EDITABLE_SAMPLE_FIELDS = (
    "vendor", "role", "file_name", "platform",
    "camera_pixels", "isp_pixels", "lens_feature", "comment",
    "shot_at", "resolution", "file_size", "scene_tag",
)

# PhotoHub 原型用 ref，库内与 PhotoComparer 用 reference
_ROLE_ALIASES = {"ref": "reference", "基准": "reference"}


def normalize_role(role: str | None) -> str:
    r = (role or "").strip()
    return _ROLE_ALIASES.get(r, r)


def hub_role(role: str | None) -> str:
    """前端四色角色：ref / ours / client / rival。"""
    r = normalize_role(role)
    if r == "reference":
        return "ref"
    if r in ("ours", "client", "rival"):
        return r
    return r or "ours"
_MAX_FIELD_LEN = 300
_MAX_FIELD_LEN_BY_NAME = {"file_name": 500}
MAX_BULK_IDS = 1000  # shortcut: 单次批量上限，需要更多时分批请求或调整此值


class SampleNotFound(LookupError):
    pass


def media_url(path: Any) -> str:
    """库内相对路径 -> /media/...；绝对路径或含 .. 的值一律不输出。"""
    p = str(path or "").strip().replace("\\", "/")
    if not p or p.startswith("/") or ".." in p.split("/") or ":" in p.split("/")[0]:
        return ""
    return f"/media/{p}"


def validate_sample_changes(changes: Any) -> dict[str, str]:
    """校验并清洗要更新的字段；失败抛 ValueError。"""
    if not isinstance(changes, dict) or not changes:
        raise ValueError("changes 必须是非空 JSON 对象")
    unknown = sorted(set(changes) - set(EDITABLE_SAMPLE_FIELDS))
    if unknown:
        raise ValueError(f"不允许更新的字段: {', '.join(map(str, unknown))}")
    clean: dict[str, str] = {}
    for key, value in changes.items():
        if not isinstance(value, str):
            raise ValueError(f"{key} 必须是字符串")
        value = value.strip()
        limit = _MAX_FIELD_LEN_BY_NAME.get(key, _MAX_FIELD_LEN)
        if len(value) > limit:
            raise ValueError(f"{key} 最长 {limit} 字")
        if key == "vendor" and not value:
            raise ValueError("vendor 不能为空")
        if key == "role":
            value = normalize_role(value)
        clean[key] = value
    return clean


def _sample_detail(conn, sample_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT s.*, c.title AS c_title, c.mode AS c_mode, c.scene AS c_scene,
               c.lighting AS c_lighting, c.created_at AS c_created_at,
               c.source_task_id AS c_source_task_id, c.screen_index AS c_screen_index
        FROM samples s JOIN comparisons c ON c.id = s.comparison_id
        WHERE s.id = ?
        """,
        (sample_id,),
    ).fetchone()
    if not row:
        return None
    r = dict(row)
    task_key = task_key_of({"source_task_id": r["c_source_task_id"], "id": r["comparison_id"]})
    title = task_display_title(r["c_title"], task_key)
    screen_index = int(r["c_screen_index"] or 0)
    try:
        scores = json.loads(r["scores"] or "{}")
    except ValueError:
        scores = {}
    meta = sample_brand_meta(r)
    sample = {
        "id": r["id"],
        "comparison_id": r["comparison_id"],
        "vendor": r["vendor"] or "",
        "brand": r["vendor"] or "",
        "role": hub_role(r["role"]),
        "role_raw": normalize_role(r["role"]),
        "role_label": role_label(r["role"]),
        "file_name": r["file_name"] or "",
        "name": r["file_name"] or f"sample-{r['id']}",
        "platform": r["platform"] or "",
        "camera_pixels": r["camera_pixels"] or "",
        "isp_pixels": r["isp_pixels"] or "",
        "lens_feature": r["lens_feature"] or "",
        "cam": meta["camera_pixels"],
        "isp": meta["isp_pixels"],
        "lens": meta["lens_feature"],
        "comment": r["comment"] or "",
        "note": r["comment"] or "",
        "shot_at": (r.get("shot_at") or "").strip() or (r.get("c_created_at") or ""),
        "shot": (r.get("shot_at") or "").strip() or (r.get("c_created_at") or ""),
        "resolution": r.get("resolution") or "",
        "res": r.get("resolution") or "",
        "file_size": r.get("file_size") or "",
        "size": r.get("file_size") or "",
        "scene": (r.get("scene_tag") or r.get("c_scene") or "").strip(),
        "scene_tag": (r.get("scene_tag") or "").strip(),
        "report": task_key,
        "chip_model": r["chip_model"] or "",
        "device": r["device"] or "",
        "firmware": r["firmware"] or "",
        "scores": scores,
        "overall": scores.get("overall") if isinstance(scores.get("overall"), (int, float)) else None,
        "score_rows": ordered_score_rows([scores]),
        "spec": brand_spec_line(meta),
        "image_url": media_url(r["image_path"]),
        "thumb_url": media_url(r["thumb_path"]),
        "src": media_url(r["image_path"]) or media_url(r["thumb_path"]),
    }
    return {
        "sample": sample,
        "task": {
            "task_key": task_key,
            "title": title,
            "mode": r["c_mode"] or "",
            "mode_label": mode_label(r["c_mode"]),
            "scene": r["c_scene"] or "",
            "lighting": r["c_lighting"] or "",
            "created_at": r["c_created_at"] or "",
            "screen_index": screen_index,
            "screen_no": screen_index + 1,
        },
        "url": f"/tasks/{task_key}?i={screen_index}",
    }


def fetch_sample(sample_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        return _sample_detail(conn, sample_id)


def update_samples(sample_ids: list[int], changes: Any) -> int:
    """批量更新，返回实际更新数量。任一 id 不存在则抛 SampleNotFound，且不写入任何数据。"""
    clean = validate_sample_changes(changes)
    ids = list(dict.fromkeys(sample_ids))
    cols = list(clean)  # 列名来自白名单，值全部走参数
    set_sql = ", ".join(f"{c} = ?" for c in cols)
    with get_conn() as conn:
        found: set[int] = set()
        for i in range(0, len(ids), 500):
            chunk = ids[i : i + 500]
            marks = ",".join("?" * len(chunk))
            found.update(
                r[0] for r in conn.execute(f"SELECT id FROM samples WHERE id IN ({marks})", chunk)
            )
        missing = [i for i in ids if i not in found]
        if missing:
            raise SampleNotFound(f"样张不存在: {', '.join(map(str, missing))}")
        try:
            conn.executemany(
                f"UPDATE samples SET {set_sql} WHERE id = ?",
                [(*clean.values(), i) for i in ids],
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return len(ids)


def _unlink_data_files(rels: list[str]) -> None:
    from .storage import DATA_DIR

    for rel in rels:
        rel = (rel or "").strip()
        if not rel:
            continue
        path = DATA_DIR / rel
        extra = []
        if path.suffix.lower() == ".pdf":
            extra = [
                path.with_name(path.stem + ".preview.pdf"),
                DATA_DIR / "thumbs" / f"{path.stem}_cover.jpg",
            ]
        for f in [path, *extra]:
            try:
                if f.is_file():
                    f.unlink()
            except OSError:
                pass


def delete_samples(sample_ids: list[int]) -> int:
    """删除样张（库记录 + 磁盘原图/缩略图）。任一 id 不存在则整批失败。"""
    ids = list(dict.fromkeys(int(i) for i in sample_ids))
    if not ids:
        raise ValueError("sample_ids 不能为空")
    file_rels: list[str] = []
    with get_conn() as conn:
        found: set[int] = set()
        for i in range(0, len(ids), 500):
            chunk = ids[i : i + 500]
            marks = ",".join("?" * len(chunk))
            rows = conn.execute(
                f"SELECT id, image_path, thumb_path FROM samples WHERE id IN ({marks})",
                chunk,
            ).fetchall()
            for r in rows:
                found.add(int(r["id"]))
                if r["image_path"]:
                    file_rels.append(r["image_path"])
                if r["thumb_path"]:
                    file_rels.append(r["thumb_path"])
        missing = [i for i in ids if i not in found]
        if missing:
            raise SampleNotFound(f"样张不存在: {', '.join(map(str, missing))}")
        try:
            for i in range(0, len(ids), 500):
                chunk = ids[i : i + 500]
                marks = ",".join("?" * len(chunk))
                conn.execute(f"DELETE FROM samples WHERE id IN ({marks})", chunk)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    _unlink_data_files(file_rels)
    return len(ids)


def delete_task(task_key: str) -> dict[str, Any]:
    """删除整份报告任务：comparisons + CASCADE samples，并清理 PDF/图片文件。"""
    task = fetch_task(task_key)
    if not task:
        raise LookupError("任务不存在")
    file_rels: list[str] = []
    screen_ids = [int(sc["id"]) for sc in (task.get("screens") or []) if sc.get("id") is not None]
    with get_conn() as conn:
        # 兜底：按 source_task_id / solo- 再查一遍，避免 hydrate 不全
        if task_key.startswith("solo-"):
            try:
                cid = int(task_key.split("-", 1)[1])
            except ValueError as exc:
                raise LookupError("任务不存在") from exc
            rows = conn.execute(
                "SELECT id, pdf_path FROM comparisons WHERE id = ?", (cid,)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, pdf_path FROM comparisons WHERE source_task_id = ?",
                (task_key,),
            ).fetchall()
        if not rows and not screen_ids:
            raise LookupError("任务不存在")
        ids = list(dict.fromkeys([*(int(r["id"]) for r in rows), *screen_ids]))
        for r in rows:
            if r["pdf_path"]:
                file_rels.append(r["pdf_path"])
        if ids:
            marks = ",".join("?" * len(ids))
            for s in conn.execute(
                f"SELECT image_path, thumb_path FROM samples WHERE comparison_id IN ({marks})",
                ids,
            ).fetchall():
                if s["image_path"]:
                    file_rels.append(s["image_path"])
                if s["thumb_path"]:
                    file_rels.append(s["thumb_path"])
            try:
                conn.execute(f"DELETE FROM comparisons WHERE id IN ({marks})", ids)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
    _unlink_data_files(list(dict.fromkeys(file_rels)))
    return {"task_key": task_key, "deleted_screens": len(ids)}


EDITABLE_TASK_FIELDS = ("title", "mode", "scene", "notes")


def update_task_meta(task_key: str, changes: Any) -> dict[str, Any]:
    """更新报告元数据（写回该任务下全部 comparisons）。"""
    if not isinstance(changes, dict):
        raise ValueError("changes 必须是对象")
    clean: dict[str, str] = {}
    for key, raw in changes.items():
        if key not in EDITABLE_TASK_FIELDS:
            raise ValueError(f"不支持的字段: {key}")
        val = "" if raw is None else str(raw).strip()
        if key == "title":
            val = val[:200]
            if not val:
                raise ValueError("title 不能为空")
        elif key == "mode":
            if val and val not in ("arena", "baseline", ""):
                # 允许中文标签映射
                from .score_schema import MODE_LABELS

                rev = {v: k for k, v in MODE_LABELS.items()}
                if val in rev:
                    val = rev[val]
                elif val not in MODE_LABELS:
                    raise ValueError("mode 仅支持 baseline / arena / 空")
        elif key == "scene":
            val = val[:80]
        elif key == "notes":
            val = val[:2000]
        clean[key] = val
    if not clean:
        raise ValueError("没有可更新的字段")

    task = fetch_task(task_key)
    if not task:
        raise LookupError("任务不存在")

    with get_conn() as conn:
        if task_key.startswith("solo-"):
            try:
                cid = int(task_key.split("-", 1)[1])
            except ValueError as exc:
                raise LookupError("任务不存在") from exc
            rows = conn.execute(
                "SELECT id, title, screen_index FROM comparisons WHERE id = ?", (cid,)
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, title, screen_index FROM comparisons
                WHERE source_task_id = ?
                ORDER BY screen_index, id
                """,
                (task_key,),
            ).fetchall()
        if not rows:
            raise LookupError("任务不存在")

        sets = []
        params_base: list[Any] = []
        if "mode" in clean:
            sets.append("mode = ?")
            params_base.append(clean["mode"])
        if "scene" in clean:
            sets.append("scene = ?")
            params_base.append(clean["scene"])
        if "notes" in clean:
            sets.append("notes = ?")
            params_base.append(clean["notes"])

        try:
            if sets:
                sql = f"UPDATE comparisons SET {', '.join(sets)} WHERE id = ?"
                conn.executemany(sql, [(*params_base, int(r["id"])) for r in rows])
            if "title" in clean:
                base = clean["title"]
                # 多屏保留「· 第N屏」后缀
                for r in rows:
                    idx = int(r["screen_index"] or 0)
                    new_title = base if len(rows) == 1 else f"{base} · 第{idx + 1}屏"
                    conn.execute(
                        "UPDATE comparisons SET title = ? WHERE id = ?",
                        (new_title, int(r["id"])),
                    )
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    updated = fetch_task(task_key)
    assert updated
    return {
        "task_key": task_key,
        "title": updated.get("title") or "",
        "mode": updated.get("mode") or "",
        "mode_label": updated.get("mode_label") or "",
        "scene": updated.get("scene") or "",
        "notes": updated.get("notes") or "",
    }


def import_photos(
    files: list[tuple[str, bytes]],
    *,
    vendor: str,
    role: str = "ours",
    platform: str = "",
    camera_pixels: str = "",
    isp_pixels: str = "",
    lens_feature: str = "",
    shot_at: str = "",
    scene_tag: str = "",
    resolution: str = "",
    comment: str = "",
    kind: str = "compare",
) -> list[dict[str, Any]]:
    """导入样张。kind=archive 写入非对比样张仓（不进报告库）；默认 compare 为原 Hub 导入批次。"""
    from datetime import datetime

    from .storage import probe_image_meta, save_image

    if not files:
        raise ValueError("没有可导入的图片")
    vendor = (vendor or "").strip() or "待填写"
    role = normalize_role(role) or "ours"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    is_archive = (kind or "").strip().lower() in ("archive", "solo", "library", "noncompare")
    if is_archive:
        source = "photo-archive"
        task_id = f"archive-{stamp}"
        title = f"非对比样张 · {stamp}"
        notes = comment or "非对比样张备份"
        mode = ""
        default_comment = "非对比样张仓"
    else:
        source = "photohub"
        task_id = f"hub-import-{stamp}"
        title = f"PhotoHub 导入 · {stamp}"
        notes = comment or "本机导入"
        mode = "baseline"
        default_comment = "本机导入 · 批次参数"
    created: list[int] = []
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO comparisons (
              title, scene, lighting, environment, notes, source, source_task_id,
              screen_index, mode, ai_summary
            ) VALUES (?, ?, '', '', ?, ?, ?, 0, ?, '')
            """,
            (title, scene_tag or "", notes, source, task_id, mode),
        )
        comparison_id = int(cur.lastrowid)
        for i, (name, raw) in enumerate(files):
            image_path, thumb_path = save_image(raw, name)
            auto_res, auto_size = probe_image_meta(raw)
            cur2 = conn.execute(
                """
                INSERT INTO samples (
                  comparison_id, vendor, chip_model, device, firmware, scores, comment,
                  image_path, thumb_path, sort_order, role, file_name,
                  platform, camera_pixels, isp_pixels, lens_feature,
                  shot_at, resolution, file_size, scene_tag
                ) VALUES (?, ?, ?, ?, ?, '{}', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    comparison_id,
                    vendor,
                    platform,
                    lens_feature,
                    isp_pixels,
                    comment or default_comment,
                    image_path,
                    thumb_path,
                    i,
                    role,
                    name,
                    platform,
                    camera_pixels,
                    isp_pixels,
                    lens_feature,
                    shot_at or datetime.now().strftime("%Y-%m-%d %H:%M"),
                    resolution or auto_res,
                    auto_size,
                    scene_tag,
                ),
            )
            created.append(int(cur2.lastrowid))
        conn.commit()
    return [fetch_sample(i) for i in created if fetch_sample(i)]


def _norm_report_key(text: str) -> str:
    """把报告名压成可匹配键：去扩展名、前缀、「第N屏」、空白与符号。"""
    import re
    from pathlib import Path

    s = Path(text or "").stem
    s = re.sub(r"^(真实报告|报告|pdf)[_=\-\s]*", "", s, flags=re.I)
    s = re.sub(r"\.pdf$", "", s, flags=re.I)
    s = re.sub(r"[·\-_\s]*第\s*\d+\s*屏.*$", "", s)
    s = re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff]+", "", s)
    return s.lower()


def _find_task_key_for_pdf_title(
    conn, title: str, *, exclude_keys: set[str] | None = None
) -> str | None:
    """按文件名挂回已有对比任务（有样张的优先），避免 PDF 孤儿报告。"""
    needle = _norm_report_key(title)
    if len(needle) < 4:
        return None
    exclude = exclude_keys or set()
    rows = conn.execute(
        "SELECT id, title, source, source_task_id FROM comparisons ORDER BY id DESC"
    ).fetchall()
    buckets: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = task_key_of(dict(row))
        if key in exclude:
            continue
        n = int(
            conn.execute(
                "SELECT COUNT(*) FROM samples WHERE comparison_id = ?", (row["id"],)
            ).fetchone()[0]
        )
        # 仅 PDF 空壳不当作挂载目标
        if (row["source"] or "") == "photohub-pdf" and n == 0:
            continue
        norm = _norm_report_key(row["title"] or key)
        cur = buckets.get(key)
        if not cur:
            buckets[key] = {"norms": {norm}, "samples": n, "title": row["title"] or key}
        else:
            cur["samples"] += n
            if norm:
                cur["norms"].add(norm)
    scored: list[tuple[int, int, str]] = []
    for key, meta in buckets.items():
        best = 0
        for hay in meta["norms"]:
            if not hay:
                continue
            if needle == hay:
                best = max(best, 100)
            elif needle in hay or hay in needle:
                best = max(best, 80)
        if best <= 0:
            continue
        scored.append((meta["samples"], best, key))
    if not scored:
        return None
    # 先比样张数，再比名字相似度 —— 有图的任务永远优先于空壳
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return scored[0][2]


def import_pdf_reports(files: list[tuple[str, bytes]]) -> list[dict[str, Any]]:
    """导入 PDF：优先从 PDF 解析样张建对比任务；否则挂同名任务；再不行才存仅 PDF。"""
    import re
    from datetime import datetime
    from pathlib import Path

    from .pdf_import import materialize_extracted_report, parse_pdf_bytes
    from .storage import save_pdf

    if not files:
        raise ValueError("没有可导入的 PDF")
    out: list[dict[str, Any]] = []
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    for i, (name, raw) in enumerate(files):
        title = Path(name or "report.pdf").name
        pdf_path, pdf_size = save_pdf(raw, name)
        try:
            import pymupdf as fitz

            pages = max(1, fitz.open(stream=raw, filetype="pdf").page_count)
        except Exception:
            pages = max(1, len(re.findall(rb"/Type\s*/Page\b", raw)))

        # 1) 从 PDF 抽图建任务（PhotoComparer 导出报告主路径）
        try:
            extracted = parse_pdf_bytes(raw, title)
        except Exception:
            extracted = None
        if extracted and extracted.screens:
            # 若库里已有同名且带样张的任务，只挂 PDF，不覆盖已有样张
            with get_conn() as conn:
                matched = _find_task_key_for_pdf_title(conn, title)
                sample_n = 0
                if matched:
                    if matched.startswith("solo-"):
                        ids = [int(matched.split("-", 1)[1])]
                    else:
                        ids = [
                            int(r[0])
                            for r in conn.execute(
                                "SELECT id FROM comparisons WHERE source_task_id = ?",
                                (matched,),
                            ).fetchall()
                        ]
                    if ids:
                        sample_n = int(
                            conn.execute(
                                f"SELECT COUNT(*) FROM samples WHERE comparison_id IN ({','.join('?'*len(ids))})",
                                ids,
                            ).fetchone()[0]
                        )
                if matched and sample_n > 0:
                    conn.execute(
                        f"UPDATE comparisons SET pdf_path = ?, pdf_size = ?, pdf_pages = ? WHERE id IN ({','.join('?'*len(ids))})",
                        (pdf_path, pdf_size, pages, *ids),
                    )
                    conn.commit()
                    out.append(
                        {
                            "task_key": matched,
                            "title": title,
                            "pdf_path": pdf_path,
                            "pdf_url": media_url(pdf_path),
                            "size": pdf_size,
                            "pages": pages,
                            "attached": True,
                            "extracted": False,
                            "photo_count": sample_n,
                            "note": f"已挂到对比任务 {matched}（保留原有 {sample_n} 张样张）",
                        }
                    )
                    continue

            info = materialize_extracted_report(
                extracted,
                pdf_path=pdf_path,
                pdf_size=pdf_size,
                pdf_pages=pages,
            )
            info["size"] = pdf_size
            info["pages"] = pages
            out.append(info)
            continue

        # 2) 挂到已有同名任务
        with get_conn() as conn:
            matched = _find_task_key_for_pdf_title(conn, title)
            if matched:
                if matched.startswith("solo-"):
                    ids = [int(matched.split("-", 1)[1])]
                else:
                    ids = [
                        int(r[0])
                        for r in conn.execute(
                            "SELECT id FROM comparisons WHERE source_task_id = ?",
                            (matched,),
                        ).fetchall()
                    ]
                if ids:
                    conn.execute(
                        f"UPDATE comparisons SET pdf_path = ?, pdf_size = ?, pdf_pages = ? WHERE id IN ({','.join('?'*len(ids))})",
                        (pdf_path, pdf_size, pages, *ids),
                    )
                    sample_n = int(
                        conn.execute(
                            f"SELECT COUNT(*) FROM samples WHERE comparison_id IN ({','.join('?'*len(ids))})",
                            ids,
                        ).fetchone()[0]
                    )
                    conn.commit()
                    out.append(
                        {
                            "task_key": matched,
                            "title": title,
                            "pdf_path": pdf_path,
                            "pdf_url": media_url(pdf_path),
                            "size": pdf_size,
                            "pages": pages,
                            "attached": True,
                            "extracted": False,
                            "photo_count": sample_n,
                            "note": f"已挂到对比任务 {matched}（关联样张 {sample_n} 张）",
                        }
                    )
                    continue

            # 3) 仅 PDF 空壳
            task_id = f"hub-pdf-{stamp}-{i}"
            conn.execute(
                """
                INSERT INTO comparisons (
                  title, scene, lighting, environment, notes, source, source_task_id,
                  screen_index, mode, ai_summary, pdf_path, pdf_size, pdf_pages
                ) VALUES (?, '', '', '', ?, 'photohub-pdf', ?, 0, '',
                          '', ?, ?, ?)
                """,
                (
                    title,
                    "仅 PDF，未能解析出样张（非 PhotoComparer 对比页结构或无可提取大图）。",
                    task_id,
                    pdf_path,
                    pdf_size,
                    pages,
                ),
            )
            conn.commit()
            out.append(
                {
                    "task_key": task_id,
                    "title": title,
                    "pdf_path": pdf_path,
                    "pdf_url": media_url(pdf_path),
                    "size": pdf_size,
                    "pages": pages,
                    "attached": False,
                    "extracted": False,
                    "photo_count": 0,
                    "note": "未能从 PDF 解析样张，已存为仅 PDF",
                }
            )
    return out


def reconcile_orphan_pdfs() -> dict[str, Any]:
    """把已有「仅 PDF」孤儿报告尽量挂回带样张的同名任务，并删除空壳。"""
    moved: list[dict[str, Any]] = []
    kept: list[str] = []
    with get_conn() as conn:
        orphans = conn.execute(
            """
            SELECT id, title, source_task_id, pdf_path, pdf_size, pdf_pages
            FROM comparisons
            WHERE source = 'photohub-pdf' AND IFNULL(pdf_path,'') != ''
            ORDER BY id
            """
        ).fetchall()
        for row in orphans:
            oid = int(row["id"])
            sample_n = int(
                conn.execute(
                    "SELECT COUNT(*) FROM samples WHERE comparison_id = ?", (oid,)
                ).fetchone()[0]
            )
            if sample_n > 0:
                kept.append(task_key_of(dict(row)))
                continue
            self_key = task_key_of(dict(row))
            matched = _find_task_key_for_pdf_title(
                conn, row["title"] or "", exclude_keys={self_key}
            )
            if not matched or matched == self_key:
                kept.append(self_key)
                continue
            if matched.startswith("solo-"):
                ids = [int(matched.split("-", 1)[1])]
            else:
                ids = [
                    int(r[0])
                    for r in conn.execute(
                        "SELECT id FROM comparisons WHERE source_task_id = ?",
                        (matched,),
                    ).fetchall()
                ]
            if not ids:
                kept.append(task_key_of(dict(row)))
                continue
            conn.execute(
                f"UPDATE comparisons SET pdf_path = ?, pdf_size = ?, pdf_pages = ? WHERE id IN ({','.join('?'*len(ids))})",
                (row["pdf_path"], row["pdf_size"], int(row["pdf_pages"] or 0), *ids),
            )
            conn.execute("DELETE FROM comparisons WHERE id = ?", (oid,))
            moved.append(
                {
                    "from": task_key_of(dict(row)),
                    "to": matched,
                    "title": row["title"],
                }
            )
        conn.commit()
    return {"moved": moved, "kept_orphans": kept}
