"""筛选验证用种子数据脚本 — 请勿当正式业务数据导入生产库。"""
#!/usr/bin/env python3
"""上传少量不同参数样例，方便验证筛选（不全量导入）。"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from import_brand_folders import list_images, rough_scores  # noqa: E402

SRC = Path(
    "/Users/kerr/Downloads/261121 MY全志魔力宝、青橙全志魔力宝、MYBK800W"
)


def post_screen(base: str, payload: dict, files: list[tuple[str, bytes]]) -> dict:
    boundary = "----pcbSeedBoundary"
    body = bytearray()
    body.extend(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="payload"\r\n'
            f"Content-Type: application/json\r\n\r\n"
            f"{json.dumps(payload, ensure_ascii=False)}\r\n"
        ).encode("utf-8")
    )
    for fname, content in files:
        body.extend(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="files"; filename="{fname}"\r\n'
                f"Content-Type: image/jpeg\r\n\r\n"
            ).encode("utf-8")
        )
        body.extend(content)
        body.extend(b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode("utf-8"))
    req = urllib.request.Request(
        base.rstrip("/") + "/api/comparisons",
        data=bytes(body),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode("utf-8"))


def upload_task(
    base: str,
    *,
    title: str,
    task_id: str,
    mode: str,
    brands: list[dict],
    limit: int = 2,
) -> None:
    lists = []
    for b in brands:
        files = list_images(Path(b["path"]))
        if not files:
            raise SystemExit(f"无图: {b['path']}")
        lists.append((b, files[:limit]))

    n = min(len(files) for _, files in lists)
    print(f"\n== {title} ({n} 屏) ==")
    for i in range(n):
        samples = []
        blobs: list[tuple[str, bytes]] = []
        for bi, (b, files) in enumerate(lists):
            fp = files[i]
            samples.append(
                {
                    "vendor": b["vendor"],
                    "role": b.get("role") or "rival",
                    "platform": b.get("platform") or "",
                    "camera_pixels": b.get("camera_pixels") or "",
                    "isp_pixels": b.get("isp_pixels") or "",
                    "lens_feature": b.get("lens_feature") or "",
                    "image_index": bi,
                    "file_name": fp.name,
                    "scores": rough_scores(fp),
                    "comment": "筛选验证样例",
                }
            )
            blobs.append((fp.name, fp.read_bytes()))
        payload = {
            "title": f"{title} · 第{i + 1}屏",
            "scene": "",
            "lighting": "",
            "environment": "",
            "notes": "seed_filter_samples.py",
            "source": "filter-seed",
            "source_task_id": task_id,
            "screen_index": i,
            "mode": mode,
            "ai_summary": "",
            "samples": samples,
        }
        out = post_screen(base, payload, blobs)
        print(f"  screen {i + 1}/{n} -> {out.get('url')}")


def main() -> None:
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
    bk = SRC / "MYBK800W"
    my = SRC / "MY全志魔力宝"
    qc = SRC / "青橙全志魔力宝"
    for p in (bk, my, qc):
        if not p.is_dir():
            raise SystemExit(f"缺少目录: {p}")

    upload_task(
        base,
        title="筛选样例 · 魔样 BK800W 尖头",
        task_id="seed-bk800w-tip",
        mode="baseline",
        limit=2,
        brands=[
            {
                "vendor": "魔样BK800W尖头",
                "role": "ours",
                "platform": "BK",
                "camera_pixels": "800W",
                "isp_pixels": "200W",
                "lens_feature": "尖头",
                "path": bk,
            }
        ],
    )
    upload_task(
        base,
        title="筛选样例 · 魔样 BK500W 平头",
        task_id="seed-bk500w-flat",
        mode="baseline",
        limit=2,
        brands=[
            {
                "vendor": "魔样BK500W平头",
                "role": "ours",
                "platform": "BK",
                "camera_pixels": "500W",
                "isp_pixels": "200W",
                "lens_feature": "平头",
                "path": bk,
            }
        ],
    )
    upload_task(
        base,
        title="筛选样例 · BK800W vs CV200W",
        task_id="seed-bk-vs-cv",
        mode="arena",
        limit=2,
        brands=[
            {
                "vendor": "魔样BK800W",
                "role": "ours",
                "platform": "BK",
                "camera_pixels": "800W",
                "isp_pixels": "200W",
                "lens_feature": "尖头",
                "path": bk,
            },
            {
                "vendor": "友商CV200W",
                "role": "rival",
                "platform": "CV",
                "camera_pixels": "200W",
                "isp_pixels": "200W",
                "lens_feature": "平头",
                "path": my,
            },
        ],
    )
    upload_task(
        base,
        title="筛选样例 · 全志像素对比",
        task_id="seed-aw-pixels",
        mode="arena",
        limit=2,
        brands=[
            {
                "vendor": "MY全志800W尖头",
                "role": "ours",
                "platform": "全志",
                "camera_pixels": "800W",
                "isp_pixels": "400W",
                "lens_feature": "尖头",
                "path": my,
            },
            {
                "vendor": "青橙全志500W平头",
                "role": "rival",
                "platform": "全志",
                "camera_pixels": "500W",
                "isp_pixels": "200W",
                "lens_feature": "平头",
                "path": qc,
            },
        ],
    )
    upload_task(
        base,
        title="筛选样例 · 参考 AK1300W",
        task_id="seed-ak-ref",
        mode="baseline",
        limit=1,
        brands=[
            {
                "vendor": "行业AK1300W",
                "role": "reference",
                "platform": "AK",
                "camera_pixels": "1300W",
                "isp_pixels": "800W",
                "lens_feature": "尖头",
                "path": bk,
            }
        ],
    )
    print("\n筛选样例完成。")


if __name__ == "__main__":
    main()
