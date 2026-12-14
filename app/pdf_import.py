"""从 PhotoComparer / PhotoHub 导出的 PDF 解析样张，挂回对比任务。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pymupdf as fitz

from .storage import probe_image_meta, save_image
from .tasks import _norm_report_key, media_url, task_key_of
from .db import get_conn
from .score_schema import normalize_scores


# PhotoComparer 叠字导出：维度常以「曝光4.4」胶合词出现在图下方
DIM_SHORT_TO_KEY = {
    "曝光": "exp",
    "清晰": "sharp",
    "白平": "wb",
    "动态": "dr",
    "暗部": "shad",
    "光学": "opt",
    "饱和": "sat",
    "亮细": "light",
    "综合": "overall",
}
GLUED_DIM_RE = re.compile(
    r"^(曝光|清晰|白平|动态|暗部|光学|饱和|亮细|综合)(\d+(?:\.\d+)?)$"
)

ROLE_WORDS = ("我们", "友商", "基准", "客户", "参照")
ROLE_MAP = {
    "我们": "ours",
    "友商": "rival",
    "基准": "reference",
    "参照": "reference",
    "客户": "client",
}
# 名称里夹带的角色词：必须拆开，不能把「友商」「客户」写进品牌名
ROLE_TOKEN_RE = re.compile(
    r"^(?P<prefix>我们|友商|基准|客户|参照)(?P<name>.+)$|"
    r"^(?P<name2>.+?)(?P<suffix>我们|友商|基准|客户|参照)$"
)

SCREEN_RE = re.compile(r"第\s*(\d+)\s*/\s*(\d+)\s*张")
OVERALL_RE = re.compile(
    r"本屏综合[：:]\s*(.+?)(?:\n|$)",
)
SCORE_PAIR_RE = re.compile(
    r"([^\s·：:（(]+)\s*([0-9]+(?:\.[0-9]+)?)\s*(?:（[^）]*）|\([^)]*\))?"
)
BRAND_LINE_RE = re.compile(
    r"^(.+?)(我们|友商|基准|客户|参照)\s*$"
)


# 业务习惯：这些品牌名本身就是「客户侧」称呼，默认归客户（封面显式「友商/竞品」时可再改）
KNOWN_CLIENT_HINTS = ("青橙",)
KNOWN_OURS_HINTS = ("魔样", "MYBK", "MY全志", "MY ")


def split_vendor_role(raw: str, default_role: str = "rival") -> tuple[str, str]:
    """把「友商CV200W / 青橙友商 / 客户申聚」拆成 (真实品牌名, role)。"""
    text = (raw or "").strip()
    if not text:
        return "", default_role
    m = ROLE_TOKEN_RE.match(text)
    if m:
        token = m.group("prefix") or m.group("suffix")
        name = (m.group("name") or m.group("name2") or "").strip(" ·_-/")
        role = ROLE_MAP.get(token or "", default_role)
        # 防止拆完只剩空名
        if name and name not in ROLE_WORDS:
            # 「青橙友商」这类：名字是客户品牌时，优先归客户，除非词是「竞品」语义且标题另有说明
            if token == "友商" and any(h in name for h in KNOWN_CLIENT_HINTS):
                return name, "client"
            return name, role
    # 无角色词：按品牌名习惯归类
    if any(h in text for h in KNOWN_CLIENT_HINTS):
        return text, "client"
    if any(text.startswith(h) or h in text for h in KNOWN_OURS_HINTS):
        return text, "ours" if default_role in ("rival", "ours", "") else default_role
    return text, default_role


def infer_role_from_report_title(title: str, vendor: str, current_role: str = "") -> str:
    """根据报告名推断类别：标题含客户/友商时，校正非我方品牌。"""
    t = title or ""
    v = vendor or ""
    cur = (current_role or "").strip()
    if cur in ("ours", "reference") or any(v.startswith(h) or h in v for h in ("魔样", "MY")):
        if cur in ("ours", "reference"):
            return cur
        if any(v.startswith(h) for h in ("魔样", "MY")):
            return "ours"
    if "客户" in t and "友商" not in t and "竞品" not in t:
        return "client"
    if ("友商" in t or "竞品" in t) and "客户" not in t:
        return "rival"
    if any(h in v for h in KNOWN_CLIENT_HINTS):
        return "client"
    return cur or "rival"
SPEC_RE = re.compile(
    r"(?:摄像头\s*)?(\d+\s*W).*?(?:ISP\s*)?(\d+\s*W)?",
    re.I,
)


@dataclass
class BrandMeta:
    vendor: str
    role: str = "rival"
    platform: str = ""
    camera_pixels: str = ""
    isp_pixels: str = ""
    lens_feature: str = ""


@dataclass
class ExtractedSample:
    vendor: str
    role: str
    image_bytes: bytes
    file_name: str
    scores: dict[str, float] = field(default_factory=dict)
    platform: str = ""
    camera_pixels: str = ""
    isp_pixels: str = ""
    lens_feature: str = ""
    resolution: str = ""
    file_size: str = ""


@dataclass
class ExtractedScreen:
    screen_index: int
    samples: list[ExtractedSample]


@dataclass
class ExtractedReport:
    title: str
    mode: str
    task_key: str
    brands: list[BrandMeta]
    screens: list[ExtractedScreen]
    source: str = "pdf-extract"
    notes: str = ""


def _slug_task_key(title: str) -> str:
    base = _norm_report_key(title) or "pdf-task"
    base = re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff\-]+", "-", base).strip("-")
    return (base or "pdf-task")[:64]


def _parse_cover_brands(text: str) -> list[BrandMeta]:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    brands: list[BrandMeta] = []
    i = 0
    while i < len(lines):
        m = BRAND_LINE_RE.match(lines[i])
        if m:
            vendor, role = split_vendor_role(
                m.group(1).strip() + m.group(2),
                default_role=ROLE_MAP.get(m.group(2), "rival"),
            )
            # 行本身已是「品牌+角色」时，优先用行尾角色
            role = ROLE_MAP.get(m.group(2), role)
            vendor = vendor or m.group(1).strip()
            platform = camera = isp = lens = ""
            if i + 1 < len(lines):
                spec = lines[i + 1]
                if not BRAND_LINE_RE.match(spec) and "评测" not in spec and "第" not in spec[:2]:
                    # BK · 摄像头800W · ISP200W · 25 张
                    parts = [p.strip() for p in re.split(r"[·|/]", spec) if p.strip()]
                    for p in parts:
                        if re.fullmatch(r"\d+\s*张", p):
                            continue
                        if "未填" in p:
                            continue
                        if p.upper().startswith("ISP") or "ISP" in p.upper():
                            isp = re.sub(r"(?i)ISP\s*", "", p).strip()
                        elif "摄像头" in p or re.search(r"\d+\s*W", p):
                            camera = re.sub(r"(?i)摄像头\s*", "", p).strip()
                        elif "镜头" in p:
                            lens = p
                        elif not platform and len(p) <= 24:
                            platform = p
                    i += 1
            if vendor and vendor not in ROLE_WORDS:
                brands.append(
                    BrandMeta(
                        vendor=vendor,
                        role=role,
                        platform=platform,
                        camera_pixels=camera,
                        isp_pixels=isp,
                        lens_feature=lens,
                    )
                )
        i += 1
    # 去重保序
    seen = set()
    out = []
    for b in brands:
        if b.vendor in seen or b.vendor in ROLE_WORDS:
            continue
        seen.add(b.vendor)
        out.append(b)
    return out


def _parse_mode(text: str) -> str:
    if "有基准" in text or "开发调优" in text:
        return "baseline"
    return "arena"


def _parse_title(text: str, fallback: str) -> str:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    # PhotoComparer 封面第 2 行通常是任务名
    for ln in lines[:6]:
        if ln in ("魔样科技画质对比报告", "画质对比报告") or ln.startswith("CAMERA"):
            continue
        if "画质对比报告" in ln and len(ln) < 20:
            continue
        if re.match(r"^\d+\s*/\s*\d+$", ln):
            continue
        if "无基准" in ln or "有基准" in ln or "市场对比" in ln:
            continue
        if "品牌" in ln and "屏" in ln:
            continue
        return ln
    return Path(fallback).stem


def _overall_scores(text: str) -> dict[str, float]:
    out: dict[str, float] = {}
    m = OVERALL_RE.search(text or "")
    if not m:
        return out
    chunk = m.group(1)
    for brand, score in SCORE_PAIR_RE.findall(chunk):
        brand = brand.strip().strip("·")
        if brand in ("最高", "最低", "本屏综合"):
            continue
        try:
            out[brand] = float(score)
        except ValueError:
            pass
    return out


def _dimension_scores_ltr(page: fitz.Page, image_xs: list[float]) -> list[dict[str, float]]:
    """按样张左→右，从页面胶合词（曝光4.4）抽取各维度分。

    不用「离图左缘最近」——分数条往往在图内偏右，会被错判到下一列。
    改为把胶合词按 x 空隙聚成与样张数相同的列，再按左→右对齐。
    """
    n = len(image_xs)
    out: list[dict[str, float]] = [{} for _ in range(n)]
    if n == 0:
        return out
    words = page.get_text("words") or []
    items: list[tuple[float, str, float]] = []
    for w in words:
        m = GLUED_DIM_RE.match(str(w[4] or ""))
        if not m:
            continue
        key = DIM_SHORT_TO_KEY.get(m.group(1))
        if not key:
            continue
        try:
            val = float(m.group(2))
        except ValueError:
            continue
        items.append((float(w[0]), key, val))
    if not items:
        return out
    items.sort(key=lambda t: t[0])
    if n == 1:
        for _, key, val in items:
            out[0][key] = val
        return out

    # 在最大空隙处切开，得到 n 列
    gaps = [(items[i + 1][0] - items[i][0], i) for i in range(len(items) - 1)]
    cuts = sorted(i for _, i in sorted(gaps, reverse=True)[: n - 1])
    groups: list[list[tuple[float, str, float]]] = []
    start = 0
    for cut in cuts:
        groups.append(items[start : cut + 1])
        start = cut + 1
    groups.append(items[start:])

    # 样张槽位也按 x 排序后对齐
    slot_order = sorted(range(n), key=lambda i: image_xs[i])
    for gi, group in enumerate(groups):
        if gi >= len(slot_order):
            break
        slot = slot_order[gi]
        for _, key, val in group:
            out[slot][key] = val
    return out


def _page_large_images(doc: fitz.Document, page: fitz.Page) -> list[tuple[float, int, bytes, int, int]]:
    """返回按从左到右排序的大图：(x, xref, bytes, w, h)。"""
    infos = {
        i["xref"]: i
        for i in page.get_image_info(xrefs=True)
        if i.get("xref")
    }
    out: list[tuple[float, int, bytes, int, int]] = []
    seen: set[int] = set()
    for img in page.get_images(full=True):
        xref = int(img[0])
        if xref in seen:
            continue
        w, h = int(img[2] or 0), int(img[3] or 0)
        if w < 600 or h < 400:
            continue
        try:
            data = doc.extract_image(xref)
        except Exception:
            continue
        raw = data.get("image") or b""
        if len(raw) < 8_000:
            continue
        info = infos.get(xref) or {}
        bbox = info.get("bbox") or (0, 0, 0, 0)
        x = float(bbox[0])
        out.append((x, xref, raw, w, h))
        seen.add(xref)
    out.sort(key=lambda t: t[0])
    return out


def parse_pdf_bytes(pdf_bytes: bytes, original_name: str = "report.pdf") -> ExtractedReport | None:
    """解析 PDF；能抽到至少 1 屏样张才返回。"""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    try:
        cover = doc[0].get_text("text") if doc.page_count else ""
        full_head = "\n".join((doc[i].get_text("text") or "") for i in range(min(2, doc.page_count)))
        # PhotoComparer 导出特征
        is_pc = ("画质对比报告" in cover) or bool(SCREEN_RE.search(full_head)) or ("本屏综合" in full_head)
        # Hub fpdf 也可能有图，尽量通用抽
        title = _parse_title(cover, original_name)
        mode = _parse_mode(cover + "\n" + full_head)
        brands = _parse_cover_brands(cover)
        if not brands:
            # 从封面「对比对象：A / 友商B / 客户C」兜底；角色词不得进品牌名
            m = re.search(r"对比对象[：:]\s*(.+)", cover)
            if m:
                for name in re.split(r"[/|｜]", m.group(1)):
                    name = name.strip()
                    if not name:
                        continue
                    vendor, role = split_vendor_role(name, default_role="rival")
                    if vendor and vendor not in ROLE_WORDS:
                        brands.append(BrandMeta(vendor=vendor, role=role))

        screens: list[ExtractedScreen] = []
        for page in doc:
            text = page.get_text("text") or ""
            sm = SCREEN_RE.search(text)
            if not sm and is_pc:
                continue
            images = _page_large_images(doc, page)
            if len(images) < 1:
                continue
            screen_index = int(sm.group(1)) - 1 if sm else len(screens)
            if screen_index < 0:
                screen_index = 0
            scores_map = _overall_scores(text)
            dim_by_slot = _dimension_scores_ltr(page, [float(t[0]) for t in images])
            samples: list[ExtractedSample] = []
            for i, (_x, _xref, raw, w, h) in enumerate(images):
                brand = brands[i] if i < len(brands) else BrandMeta(vendor=f"品牌{i+1}")
                overall = None
                for key, val in scores_map.items():
                    if key in brand.vendor or brand.vendor in key:
                        overall = val
                        break
                # 按左→右顺序：分数表也可能按显示顺序
                if overall is None and len(scores_map) == len(images):
                    overall = list(scores_map.values())[i]
                raw_scores = dict(dim_by_slot[i] if i < len(dim_by_slot) else {})
                if overall is not None:
                    raw_scores["overall"] = overall
                elif "overall" not in raw_scores:
                    # 胶合词没有综合时，用同侧已抽到的维度不补 overall
                    pass
                scores = normalize_scores(raw_scores)
                res, size = probe_image_meta(raw)
                if not res and w and h:
                    res = f"{w}×{h}"
                ext = "jpg"
                role = infer_role_from_report_title(title, brand.vendor, brand.role)
                samples.append(
                    ExtractedSample(
                        vendor=brand.vendor,
                        role=role,
                        image_bytes=raw,
                        file_name=f"{brand.vendor}-s{screen_index+1}.{ext}",
                        scores=scores,
                        platform=brand.platform,
                        camera_pixels=brand.camera_pixels,
                        isp_pixels=brand.isp_pixels,
                        lens_feature=brand.lens_feature,
                        resolution=res,
                        file_size=size,
                    )
                )
            if samples:
                screens.append(ExtractedScreen(screen_index=screen_index, samples=samples))

        if not screens:
            return None

        # 屏序去重（同屏取更完整的）
        by_idx: dict[int, ExtractedScreen] = {}
        for sc in screens:
            prev = by_idx.get(sc.screen_index)
            if not prev or len(sc.samples) >= len(prev.samples):
                by_idx[sc.screen_index] = sc
        screens = [by_idx[k] for k in sorted(by_idx)]

        task_key = _slug_task_key(title)
        # 若 PDF 文本带任务 ID
        m = re.search(r"任务\s*ID[：:]\s*([^\s]+)", cover + "\n" + full_head)
        if m:
            task_key = re.sub(r"[^\w\u4e00-\u9fff\-]+", "-", m.group(1)).strip("-")[:64] or task_key

        return ExtractedReport(
            title=title,
            mode=mode,
            task_key=task_key,
            brands=brands,
            screens=screens,
            source="photocomparer-pdf" if is_pc else "pdf-extract",
            notes=f"由 PDF 解析入库 · {original_name}",
        )
    finally:
        doc.close()


def materialize_extracted_report(
    report: ExtractedReport,
    *,
    pdf_path: str = "",
    pdf_size: str = "",
    pdf_pages: int = 0,
) -> dict[str, Any]:
    """把解析结果写入 comparisons/samples，返回任务摘要。"""
    with get_conn() as conn:
        # 覆盖同 task_key 旧屏（PDF 重导入）
        old_ids = [
            int(r[0])
            for r in conn.execute(
                "SELECT id FROM comparisons WHERE source_task_id = ?",
                (report.task_key,),
            ).fetchall()
        ]
        if old_ids:
            marks = ",".join("?" * len(old_ids))
            old_files = conn.execute(
                f"SELECT image_path, thumb_path FROM samples WHERE comparison_id IN ({marks})",
                old_ids,
            ).fetchall()
            from .tasks import _unlink_data_files

            rels: list[str] = []
            for r in old_files:
                if r["image_path"]:
                    rels.append(r["image_path"])
                if r["thumb_path"]:
                    rels.append(r["thumb_path"])
            conn.execute(f"DELETE FROM samples WHERE comparison_id IN ({marks})", old_ids)
            conn.execute(f"DELETE FROM comparisons WHERE id IN ({marks})", old_ids)
            _unlink_data_files(list(dict.fromkeys(rels)))

        sample_count = 0
        first_cid = None
        for sc in report.screens:
            title = f"{report.title} · 第{sc.screen_index + 1}屏"
            cur = conn.execute(
                """
                INSERT INTO comparisons (
                  title, scene, lighting, environment, notes, source, source_task_id,
                  screen_index, mode, ai_summary, pdf_path, pdf_size, pdf_pages
                ) VALUES (?, '', '', '', ?, ?, ?, ?, ?, '', ?, ?, ?)
                """,
                (
                    title,
                    report.notes,
                    report.source,
                    report.task_key,
                    sc.screen_index,
                    report.mode,
                    pdf_path,
                    pdf_size,
                    pdf_pages,
                ),
            )
            cid = int(cur.lastrowid)
            if first_cid is None:
                first_cid = cid
            for i, s in enumerate(sc.samples):
                image_path, thumb_path = save_image(s.image_bytes, s.file_name)
                resolution = s.resolution
                file_size = s.file_size
                if not resolution or not file_size:
                    r2, z2 = probe_image_meta(s.image_bytes)
                    resolution = resolution or r2
                    file_size = file_size or z2
                import json

                conn.execute(
                    """
                    INSERT INTO samples (
                      comparison_id, vendor, chip_model, device, firmware,
                      scores, comment, image_path, thumb_path, sort_order,
                      role, file_name, platform, camera_pixels, isp_pixels, lens_feature,
                      resolution, file_size
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cid,
                        s.vendor,
                        s.platform,
                        s.lens_feature,
                        s.isp_pixels,
                        json.dumps(s.scores or {}, ensure_ascii=False),
                        "PDF 解析样张",
                        image_path,
                        thumb_path,
                        i,
                        s.role,
                        s.file_name,
                        s.platform,
                        s.camera_pixels,
                        s.isp_pixels,
                        s.lens_feature,
                        resolution,
                        file_size,
                    ),
                )
                sample_count += 1
        conn.commit()

    return {
        "task_key": report.task_key,
        "title": report.title,
        "mode": report.mode,
        "screen_count": len(report.screens),
        "photo_count": sample_count,
        "brands": [b.vendor for b in report.brands],
        "pdf_path": pdf_path,
        "pdf_url": media_url(pdf_path) if pdf_path else "",
        "url": f"/tasks/{report.task_key}",
        "extracted": True,
        "attached": True,
        "note": f"已从 PDF 解析 {len(report.screens)} 屏 / {sample_count} 张样张",
    }


def backfill_dimension_scores_from_pdf(
    pdf_abs: Path,
    *,
    source_task_id: str | None = None,
) -> dict[str, Any]:
    """不重抽图，只把 PDF 里的维度分写回已有 samples.scores。"""
    import json

    from .storage import DATA_DIR

    pdf_abs = Path(pdf_abs)
    if not pdf_abs.is_file():
        return {"updated": 0, "error": f"PDF 不存在: {pdf_abs}"}

    rel = str(pdf_abs.relative_to(DATA_DIR)) if str(pdf_abs).startswith(str(DATA_DIR)) else ""
    doc = fitz.open(str(pdf_abs))
    updated = 0
    screens_hit = 0
    try:
        with get_conn() as conn:
            if source_task_id:
                comps = conn.execute(
                    """
                    SELECT id, screen_index FROM comparisons
                    WHERE source_task_id = ?
                    ORDER BY screen_index, id
                    """,
                    (source_task_id,),
                ).fetchall()
            elif rel:
                comps = conn.execute(
                    """
                    SELECT id, screen_index FROM comparisons
                    WHERE pdf_path = ?
                    ORDER BY screen_index, id
                    """,
                    (rel,),
                ).fetchall()
            else:
                return {"updated": 0, "error": "缺少 source_task_id"}

            by_screen: dict[int, list[int]] = {}
            for r in comps:
                by_screen.setdefault(int(r["screen_index"] or 0), []).append(int(r["id"]))

            for page in doc:
                text = page.get_text("text") or ""
                sm = SCREEN_RE.search(text)
                if not sm:
                    continue
                screen_index = int(sm.group(1)) - 1
                if screen_index < 0:
                    continue
                cids = by_screen.get(screen_index) or []
                if not cids:
                    continue
                images = _page_large_images(doc, page)
                if not images:
                    continue
                dims = _dimension_scores_ltr(page, [float(t[0]) for t in images])
                scores_map = _overall_scores(text)
                screens_hit += 1
                for cid in cids:
                    samples = conn.execute(
                        """
                        SELECT id, vendor, scores, sort_order FROM samples
                        WHERE comparison_id = ?
                        ORDER BY sort_order, id
                        """,
                        (cid,),
                    ).fetchall()
                    for i, s in enumerate(samples):
                        raw = dict(dims[i] if i < len(dims) else {})
                        overall = None
                        vendor = s["vendor"] or ""
                        for key, val in scores_map.items():
                            if key in vendor or vendor in key:
                                overall = val
                                break
                        if overall is None and len(scores_map) == len(samples):
                            overall = list(scores_map.values())[i]
                        if overall is not None:
                            raw["overall"] = overall
                        else:
                            try:
                                old = json.loads(s["scores"] or "{}")
                            except Exception:
                                old = {}
                            if isinstance(old.get("overall"), (int, float)):
                                raw["overall"] = old["overall"]
                        new_scores = normalize_scores(raw)
                        if len(new_scores) <= 1 and "overall" in new_scores:
                            # 没抽到维度就别覆盖
                            if not any(k != "overall" for k in raw):
                                continue
                        conn.execute(
                            "UPDATE samples SET scores = ? WHERE id = ?",
                            (json.dumps(new_scores, ensure_ascii=False), int(s["id"])),
                        )
                        updated += 1
            conn.commit()
    finally:
        doc.close()
    return {"updated": updated, "screens": screens_hit, "pdf": str(pdf_abs.name)}
