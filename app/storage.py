import uuid
from pathlib import Path

from PIL import Image

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
THUMB_DIR = DATA_DIR / "thumbs"
REPORT_DIR = DATA_DIR / "reports"

ALLOWED_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}


def ensure_dirs() -> None:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    THUMB_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)


def format_bytes(n: int | float | None) -> str:
    try:
        size = float(n or 0)
    except (TypeError, ValueError):
        return ""
    if size <= 0:
        return ""
    mb = size / (1024 * 1024)
    if mb >= 0.1:
        return f"{mb:.1f} MB"
    kb = size / 1024
    return f"{kb:.0f} KB"


def probe_image_meta(file_bytes: bytes) -> tuple[str, str]:
    """返回 (分辨率如 1600×1200, 文件大小文案)。"""
    size_label = format_bytes(len(file_bytes))
    resolution = ""
    try:
        from io import BytesIO

        with Image.open(BytesIO(file_bytes)) as img:
            w, h = img.size
            if w and h:
                resolution = f"{w}×{h}"
    except Exception:
        pass
    return resolution, size_label


def save_pdf(file_bytes: bytes, original_name: str) -> tuple[str, str]:
    """保存 PDF，返回 (相对路径, 大小文案)。"""
    ensure_dirs()
    stem = uuid.uuid4().hex
    safe = Path(original_name or "report.pdf").name
    if not safe.lower().endswith(".pdf"):
        safe = f"{safe}.pdf"
    name = f"{stem}_{safe}"
    path = REPORT_DIR / name
    path.write_bytes(file_bytes)
    return f"reports/{name}", format_bytes(len(file_bytes))


def safe_ext(filename: str) -> str:
    ext = Path(filename or "").suffix.lower()
    return ext if ext in ALLOWED_EXT else ".jpg"


def save_image(file_bytes: bytes, original_name: str) -> tuple[str, str]:
    """Save original + thumbnail. Returns (image_rel, thumb_rel) under /media/."""
    ensure_dirs()
    stem = uuid.uuid4().hex
    ext = safe_ext(original_name)
    image_name = f"{stem}{ext}"
    thumb_name = f"{stem}_thumb.jpg"

    image_path = UPLOAD_DIR / image_name
    thumb_path = THUMB_DIR / thumb_name
    image_path.write_bytes(file_bytes)

    try:
        with Image.open(image_path) as img:
            img = img.convert("RGB") if img.mode not in ("RGB", "L") else img
            # 仅列表/底栏用；对比主图仍读 uploads 原图，不压缩原文件
            img.thumbnail((720, 720))
            img.save(thumb_path, "JPEG", quality=88, optimize=True)
    except Exception:
        # fallback: copy original as thumb name if pillow fails
        thumb_path.write_bytes(file_bytes)

    return f"uploads/{image_name}", f"thumbs/{thumb_name}"
