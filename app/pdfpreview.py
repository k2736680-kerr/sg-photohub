"""大 PDF 的轻量预览：按页栅格化生成 .preview.pdf，另出首页封面 jpg。原件不动，下载仍给原件。

注意：不要用 Document.rewrite_images()。对比报告 PDF 大量用 Pattern 贴图，
rewrite_images 会清掉 Resources/Pattern 却留下内容流里的 /Pxxx scn，浏览器预览会花屏。
"""
from __future__ import annotations

import threading
from pathlib import Path

from .storage import REPORT_DIR, THUMB_DIR, ensure_dirs

BIG_BYTES = 20 * 1024 * 1024  # 小于 20MB 的直接用原件
PREVIEW_WIDTH = 1280  # 预览页宽（像素），约 720p 横向报告
JPEG_QUALITY = 72
_lock = threading.Lock()


def _safe(name: str) -> Path | None:
    p = (REPORT_DIR / Path(name).name)
    return p if p.is_file() and p.suffix.lower() == ".pdf" and ".preview" not in p.name else None


def preview_path(src: Path) -> Path:
    return src.with_name(src.stem + ".preview.pdf")


def ensure_preview(src: Path) -> Path:
    """返回给浏览器看的 PDF：大文件走压缩版，小文件直接原件。"""
    if src.stat().st_size < BIG_BYTES:
        return src
    dst = preview_path(src)
    if dst.exists():
        return dst
    with _lock:
        if dst.exists():
            return dst
        import pymupdf

        tmp = dst.with_suffix(".tmp.pdf")
        if tmp.exists():
            tmp.unlink()
        src_doc = pymupdf.open(str(src))
        out = pymupdf.open()
        try:
            for page in src_doc:
                zoom = PREVIEW_WIDTH / max(page.rect.width, 1.0)
                pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
                new_page = out.new_page(width=page.rect.width, height=page.rect.height)
                new_page.insert_image(
                    new_page.rect,
                    stream=pix.tobytes("jpeg", jpg_quality=JPEG_QUALITY),
                )
            out.save(str(tmp), garbage=4, deflate=True)
        finally:
            out.close()
            src_doc.close()
        tmp.replace(dst)
    return dst


def ensure_cover(src: Path) -> Path:
    """首页封面图，宽 640。"""
    ensure_dirs()
    out = THUMB_DIR / f"{src.stem}_cover.jpg"
    if out.exists():
        return out
    import pymupdf

    # 封面直接从原件首页渲，避免依赖可能尚未生成的预览副本
    doc = pymupdf.open(str(src))
    try:
        page = doc[0]
        zoom = 640 / max(page.rect.width, 1)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        pix.save(str(out), jpg_quality=80)
    finally:
        doc.close()
    return out


def warm_all_async() -> None:
    """启动时后台补齐所有大 PDF 的预览与封面。"""

    def run() -> None:
        for f in sorted(REPORT_DIR.glob("*.pdf")):
            if ".preview" in f.name:
                continue
            try:
                ensure_cover(f)
                if f.stat().st_size >= BIG_BYTES:
                    ensure_preview(f)
            except Exception:
                pass

    threading.Thread(target=run, daemon=True).start()
