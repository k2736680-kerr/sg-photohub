import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "board.db"


def get_conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, decl: str) -> None:
    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS comparisons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                scene TEXT NOT NULL DEFAULT '',
                lighting TEXT NOT NULL DEFAULT '',
                environment TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS samples (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                comparison_id INTEGER NOT NULL,
                vendor TEXT NOT NULL,
                chip_model TEXT NOT NULL DEFAULT '',
                device TEXT NOT NULL DEFAULT '',
                firmware TEXT NOT NULL DEFAULT '',
                scores TEXT NOT NULL DEFAULT '{}',
                comment TEXT NOT NULL DEFAULT '',
                image_path TEXT NOT NULL DEFAULT '',
                thumb_path TEXT NOT NULL DEFAULT '',
                sort_order INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY (comparison_id) REFERENCES comparisons(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_samples_vendor ON samples(vendor);
            CREATE INDEX IF NOT EXISTS idx_comparisons_scene ON comparisons(scene);
            CREATE INDEX IF NOT EXISTS idx_comparisons_created ON comparisons(created_at);
            """
        )
        # PhotoComparer 同步扩展字段
        _ensure_column(conn, "comparisons", "source", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "comparisons", "source_task_id", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "comparisons", "screen_index", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "comparisons", "mode", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "comparisons", "ai_summary", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "samples", "role", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "samples", "file_name", "TEXT NOT NULL DEFAULT ''")
        # 对齐 PhotoComparer 建任务字段：平台 / 摄像头像素 / ISP / 镜头特征
        _ensure_column(conn, "samples", "platform", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "samples", "camera_pixels", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "samples", "isp_pixels", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "samples", "lens_feature", "TEXT NOT NULL DEFAULT ''")
        # PhotoHub 样张库扩展：拍摄时间 / 分辨率 / 大小 / 场景标签
        _ensure_column(conn, "samples", "shot_at", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "samples", "resolution", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "samples", "file_size", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "samples", "scene_tag", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "comparisons", "pdf_path", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "comparisons", "pdf_size", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "comparisons", "pdf_pages", "INTEGER NOT NULL DEFAULT 0")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_comparisons_source_task ON comparisons(source_task_id)"
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_samples_platform ON samples(platform)")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_samples_camera_pixels ON samples(camera_pixels)"
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_samples_isp ON samples(isp_pixels)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_samples_lens ON samples(lens_feature)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_samples_vendor_role ON samples(vendor, role)")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_comparisons_mode ON comparisons(mode)"
        )
        _backfill_brand_meta(conn)
        _backfill_file_meta(conn)
        conn.commit()
    # 用户 / 会话表与种子账号
    from .auth import ensure_auth_tables

    ensure_auth_tables()


def _backfill_brand_meta(conn: sqlite3.Connection) -> None:
    """从常见文件夹命名里补平台/像素（仅填空字段，不覆盖已有值）。"""
    import re

    rows = conn.execute(
        """
        SELECT id, vendor, platform, camera_pixels, isp_pixels, lens_feature
        FROM samples
        """
    ).fetchall()
    for row in rows:
        vendor = (row["vendor"] or "").strip()
        if not vendor:
            continue
        platform = (row["platform"] or "").strip()
        camera = (row["camera_pixels"] or "").strip()
        isp = (row["isp_pixels"] or "").strip()
        lens = (row["lens_feature"] or "").strip()
        if platform and camera and isp and lens:
            continue

        guessed_platform = platform
        guessed_camera = camera
        # MYBK800W / XXBK500W / BK800W
        m = re.search(r"(BK|CV|AK|HI|全志)[_\-\s]*(\d+\s*[Ww万])?", vendor, re.I)
        if m:
            if not guessed_platform:
                guessed_platform = m.group(1).upper() if m.group(1).lower() != "全志" else "全志"
            if not guessed_camera and m.group(2):
                guessed_camera = re.sub(r"\s+", "", m.group(2)).upper().replace("万", "W")
        elif "全志" in vendor and not guessed_platform:
            guessed_platform = "全志"

        if (
            guessed_platform == platform
            and guessed_camera == camera
        ):
            continue
        conn.execute(
            """
            UPDATE samples
            SET platform = ?, camera_pixels = ?
            WHERE id = ?
            """,
            (guessed_platform, guessed_camera, row["id"]),
        )


def _backfill_file_meta(conn: sqlite3.Connection) -> None:
    """补齐已有样张的文件大小 / 分辨率（仅填空）。"""
    from .storage import DATA_DIR, format_bytes

    rows = conn.execute(
        """
        SELECT id, image_path, file_size, resolution
        FROM samples
        WHERE IFNULL(file_size,'') = '' OR IFNULL(resolution,'') = ''
        """
    ).fetchall()
    for row in rows:
        rel = (row["image_path"] or "").strip().replace("\\", "/")
        if not rel or ".." in rel.split("/") or rel.startswith("/"):
            continue
        path = DATA_DIR / rel
        if not path.is_file():
            continue
        size_label = (row["file_size"] or "").strip() or format_bytes(path.stat().st_size)
        resolution = (row["resolution"] or "").strip()
        if not resolution:
            try:
                from PIL import Image

                with Image.open(path) as img:
                    w, h = img.size
                    if w and h:
                        resolution = f"{w}×{h}"
            except Exception:
                pass
        if size_label == (row["file_size"] or "") and resolution == (row["resolution"] or ""):
            continue
        conn.execute(
            "UPDATE samples SET file_size = ?, resolution = ? WHERE id = ?",
            (size_label, resolution, row["id"]),
        )
