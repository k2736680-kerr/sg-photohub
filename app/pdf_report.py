"""从对比任务生成 PDF 报告（封面 + 总结 + 分屏摘要）。"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from fpdf import FPDF

from .storage import DATA_DIR, REPORT_DIR, ensure_dirs, format_bytes
from .tasks import fetch_task, media_url

FONT_CANDIDATES = [
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def _pick_font() -> str:
    for p in FONT_CANDIDATES:
        if Path(p).is_file():
            return p
    raise RuntimeError("未找到可用中文字体，无法生成 PDF")


class ReportPDF(FPDF):
    def __init__(self, font_path: str):
        super().__init__(format="A4", unit="mm")
        self.set_auto_page_break(auto=True, margin=16)
        # TTC 需指定 index；Arial Unicode 是 ttf
        if font_path.lower().endswith(".ttc"):
            self.add_font("CN", "", font_path, uni=True)
        else:
            self.add_font("CN", "", font_path)
        self.set_font("CN", size=11)

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font("CN", size=8)
        self.set_text_color(120, 130, 150)
        self.cell(0, 8, f"SG PhotoHub  ·  第 {self.page_no()} 页", align="C")


def _safe(text: Any) -> str:
    return str(text or "").replace("\x00", "")


def build_task_pdf_bytes(task: dict[str, Any]) -> tuple[bytes, int]:
    font = _pick_font()
    pdf = ReportPDF(font)
    title = _safe(task.get("title") or task.get("task_key"))
    mode = _safe(task.get("mode_label") or task.get("mode"))
    created = _safe(task.get("created_at") or "")
    brands = task.get("brands") or []
    screens = task.get("screens") or []
    report = task.get("report") or {}
    brand_stats = report.get("brand_stats") or []
    dim_rows = report.get("dim_rows") or []
    leader = report.get("leader") or {}
    concl = _safe(task.get("notes") or task.get("ai_summary") or "")
    if not concl and leader:
        concl = (
            f"综合均分领先：{leader.get('vendor') or '—'} "
            f"（{leader.get('avg_overall')} 分，"
            f"胜 {leader.get('wins')} / 平 {leader.get('ties')} / 负 {leader.get('losses')}）。"
        )
    if not concl:
        concl = "暂无结论摘要。请结合分屏评分继续复核。"

    # ---- 封面 ----
    pdf.add_page()
    pdf.set_fill_color(8, 11, 17)
    pdf.rect(0, 0, 210, 297, "F")
    pdf.set_text_color(91, 124, 250)
    pdf.set_font("CN", size=12)
    pdf.set_xy(18, 28)
    pdf.cell(0, 8, "CAMERA IMAGE QUALITY REPORT")
    pdf.set_text_color(230, 234, 244)
    pdf.set_font("CN", size=22)
    pdf.set_xy(18, 48)
    pdf.multi_cell(174, 12, title)
    pdf.set_draw_color(91, 124, 250)
    pdf.set_line_width(0.8)
    pdf.line(18, pdf.get_y() + 4, 192, pdf.get_y() + 4)
    pdf.set_xy(18, pdf.get_y() + 12)
    pdf.set_font("CN", size=11)
    pdf.set_text_color(169, 181, 201)
    meta_lines = [
        f"对比方向：{mode or '未标注'}",
        f"对比对象：{' / '.join(_safe(b.get('vendor')) for b in brands) or '—'}",
        f"生成时间：{created or datetime.now().strftime('%Y-%m-%d %H:%M')}",
        f"屏数：{len(screens)}  ·  品牌数：{len(brands)}",
        f"任务 ID：{_safe(task.get('task_key'))}",
    ]
    for line in meta_lines:
        pdf.cell(0, 8, line, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(6)
    pdf.set_text_color(230, 234, 244)
    pdf.set_font("CN", size=13)
    pdf.cell(0, 8, "结论摘要", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("CN", size=11)
    pdf.set_text_color(185, 196, 216)
    pdf.multi_cell(174, 7, concl)
    pdf.set_xy(18, 270)
    pdf.set_font("CN", size=8)
    pdf.set_text_color(111, 122, 143)
    pdf.cell(0, 6, "INTERNAL USE ONLY · SG PhotoHub")

    # ---- 品牌总结 ----
    pdf.add_page()
    pdf.set_text_color(30, 36, 48)
    pdf.set_font("CN", size=16)
    pdf.cell(0, 10, "品牌综合对比", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    pdf.set_font("CN", size=10)
    pdf.set_fill_color(232, 237, 246)
    headers = ["品牌", "角色", "均分", "胜", "平", "负", "有效屏"]
    widths = [48, 24, 22, 18, 18, 18, 22]
    for h, w in zip(headers, widths):
        pdf.cell(w, 8, h, border=1, fill=True, align="C")
    pdf.ln()
    pdf.set_fill_color(248, 250, 253)
    for i, b in enumerate(brand_stats or brands):
        row = [
            _safe(b.get("vendor")),
            _safe(b.get("role_label") or b.get("role")),
            _safe(b.get("avg_overall") if b.get("avg_overall") is not None else "—"),
            _safe(b.get("wins", "—")),
            _safe(b.get("ties", "—")),
            _safe(b.get("losses", "—")),
            _safe(b.get("screens", "—")),
        ]
        for val, w in zip(row, widths):
            pdf.cell(w, 8, str(val)[:18], border=1, fill=(i % 2 == 0), align="C")
        pdf.ln()

    if dim_rows:
        pdf.ln(8)
        pdf.set_font("CN", size=16)
        pdf.cell(0, 10, "维度均分（领先项加粗示意）", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("CN", size=9)
        vendors = [_safe(b.get("vendor")) for b in brands][:4]
        dw = [36] + [int(150 / max(1, len(vendors)))] * len(vendors)
        pdf.set_fill_color(232, 237, 246)
        pdf.cell(dw[0], 8, "维度", border=1, fill=True, align="C")
        for i, v in enumerate(vendors):
            pdf.cell(dw[i + 1], 8, v[:10], border=1, fill=True, align="C")
        pdf.ln()
        for di, dim in enumerate(dim_rows[:12]):
            pdf.cell(dw[0], 7, _safe(dim.get("label") or dim.get("key"))[:12], border=1, fill=(di % 2 == 0))
            values = dim.get("values") or {}
            best = dim.get("best")
            for i, v in enumerate(vendors):
                num = values.get(v)
                txt = "—" if num is None else str(num)
                if v == best and num is not None:
                    txt = f"★{txt}"
                pdf.cell(dw[i + 1], 7, txt, border=1, align="C", fill=(di % 2 == 0))
            pdf.ln()

    # ---- 分屏摘要（最多 12 屏，避免过大） ----
    pdf.add_page()
    pdf.set_font("CN", size=16)
    pdf.cell(0, 10, "分屏评分摘要", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("CN", size=10)
    for idx, sc in enumerate(screens[:12]):
        samples = sc.get("samples") or []
        stitle = _safe(sc.get("title") or f"第 {idx + 1} 屏")
        pdf.ln(2)
        pdf.set_font("CN", size=11)
        pdf.set_text_color(40, 50, 70)
        pdf.cell(0, 7, f"{idx + 1}. {stitle}", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("CN", size=9)
        pdf.set_text_color(90, 100, 120)
        bits = []
        for s in samples:
            ov = (s.get("scores") or {}).get("overall")
            bits.append(
                f"{_safe(s.get('vendor'))}[{_safe(s.get('role_label'))}] "
                f"{'—' if ov is None else ov}"
            )
        pdf.multi_cell(174, 5, " · ".join(bits) or "（本屏无样张）")
        # 缩略图一行
        thumbs = []
        for s in samples[:4]:
            rel = (s.get("thumb_path") or s.get("image_path") or "").strip()
            if not rel:
                continue
            path = DATA_DIR / rel
            if path.is_file():
                thumbs.append(path)
        if thumbs:
            y = pdf.get_y() + 1
            x = 18
            for path in thumbs:
                try:
                    pdf.image(str(path), x=x, y=y, h=28)
                except Exception:
                    pass
                x += 42
            pdf.set_y(y + 30)
        if pdf.get_y() > 250 and idx < min(11, len(screens) - 1):
            pdf.add_page()
            pdf.set_font("CN", size=16)
            pdf.cell(0, 10, "分屏评分摘要（续）", new_x="LMARGIN", new_y="NEXT")

    if len(screens) > 12:
        pdf.ln(4)
        pdf.set_font("CN", size=10)
        pdf.set_text_color(120, 130, 150)
        pdf.cell(0, 6, f"另有 {len(screens) - 12} 屏未展开，请在对比台查看完整任务。")

    out = pdf.output()
    if isinstance(out, (bytes, bytearray)):
        raw = bytes(out)
    else:
        raw = str(out).encode("latin-1")
    return raw, int(pdf.page_no())


def _safe_filename_part(text: str, limit: int = 48) -> str:
    cleaned = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in (text or ""))
    cleaned = cleaned.strip("._") or "report"
    return cleaned[:limit]


def generate_task_report(task_key: str, *, force: bool = False) -> dict[str, Any]:
    """生成并落盘 PDF，写回 comparisons.pdf_path。"""
    task = fetch_task(task_key)
    if not task:
        raise LookupError("任务不存在")

    ensure_dirs()
    # 已有 PDF 且非强制：直接返回
    from .db import get_conn

    with get_conn() as conn:
        if task_key.startswith("solo-"):
            cid = int(task_key.split("-", 1)[1])
            row = conn.execute(
                "SELECT id, pdf_path, pdf_size, pdf_pages FROM comparisons WHERE id = ?",
                (cid,),
            ).fetchone()
            ids = [cid] if row else []
        else:
            rows = conn.execute(
                """
                SELECT id, pdf_path, pdf_size, pdf_pages FROM comparisons
                WHERE source_task_id = ?
                ORDER BY screen_index, id
                """,
                (task_key,),
            ).fetchall()
            ids = [int(r["id"]) for r in rows]
            row = rows[0] if rows else None

        if row and (row["pdf_path"] or "").strip() and not force:
            rel = row["pdf_path"]
            pdf_pages = int(row["pdf_pages"] or 0) or (task.get("screen_count") or 0)
            return {
                "task_key": task_key,
                "pdf_path": rel,
                "pdf_url": media_url(rel),
                "size": row["pdf_size"] or "",
                "pages": pdf_pages,
                "generated": False,
                "name": f"{task.get('title') or task_key}.pdf",
            }

        raw, pages = build_task_pdf_bytes(task)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        # 文件名必须带 task_key，避免同名「筛选样例」互相覆盖
        safe_key = _safe_filename_part(task_key, 56)
        name = f"{safe_key}_{stamp}.pdf"
        path = REPORT_DIR / name
        path.write_bytes(raw)
        rel = f"reports/{name}"
        size = format_bytes(len(raw))
        if ids:
            conn.execute(
                f"UPDATE comparisons SET pdf_path = ?, pdf_size = ?, pdf_pages = ? WHERE id IN ({','.join('?'*len(ids))})",
                (rel, size, pages, *ids),
            )
            conn.commit()

    return {
        "task_key": task_key,
        "pdf_path": rel,
        "pdf_url": media_url(rel),
        "size": size,
        "pages": pages,
        "generated": True,
        "name": name,
    }
