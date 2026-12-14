#!/usr/bin/env python3
"""
按 PhotoComparer 的用法导入多品牌目录：
  1) 选多个品牌文件夹
  2) 文件名自然排序后按序号对齐成「屏」
  3) 上传到看板

示例：
  .venv/bin/python scripts/import_brand_folders.py \\
    --base "http://127.0.0.1:8000" \\
    --task "261121 全志魔力宝对比" \\
    --mode arena \\
    --brand "MYBK800W:ours:BK:800W::: /path" \\
    --brand "MY全志魔力宝:rival:全志::::/path"
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

from PIL import Image, ImageFilter, ImageStat

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}


def natural_key(name: str):
    parts = re.split(r"(\d+)", name)
    key = []
    for p in parts:
        if p.isdigit():
            key.append((0, int(p)))
        else:
            key.append((1, p.lower()))
    return key


def list_images(folder: Path) -> list[Path]:
    files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXT]
    return sorted(files, key=lambda p: natural_key(p.name))


def rough_scores(path: Path) -> dict[str, float]:
    with Image.open(path) as im:
        rgb = im.convert("RGB")
        gray = im.convert("L")
        gray.thumbnail((512, 512))
        rgb.thumbnail((512, 512))
        edges = gray.filter(ImageFilter.FIND_EDGES)
        sharp = min(10.0, ImageStat.Stat(edges).mean[0] / 12.0)
        mean = ImageStat.Stat(gray).mean[0]
        exp = max(0.0, 10.0 - abs(mean - 118) / 12.0)
        extrema = gray.getextrema()
        dr = min(10.0, (extrema[1] - extrema[0]) / 25.5)
        r, g, b = rgb.split()
        rs, gs, bs = ImageStat.Stat(r).mean[0], ImageStat.Stat(g).mean[0], ImageStat.Stat(b).mean[0]
        sat = min(10.0, (abs(rs - gs) + abs(gs - bs) + abs(bs - rs)) / 18.0)
        wb = max(0.0, 10.0 - abs(rs - bs) / 8.0)
        shad = min(10.0, max(0.0, (60 - min(mean, 60)) / 6.0 + sharp * 0.3))
        light = min(10.0, max(0.0, (max(mean, 180) - 180) / 7.5 + sharp * 0.25))
        opt = round((sharp + dr) / 2, 1)
        vals = {
            "exp": round(exp, 1),
            "sharp": round(sharp, 1),
            "wb": round(wb, 1),
            "dr": round(dr, 1),
            "shad": round(shad, 1),
            "opt": opt,
            "sat": round(sat, 1),
            "light": round(light, 1),
        }
        nums = list(vals.values())
        nums.sort()
        overall = nums[0] * 0.35 + nums[1] * 0.2 + sum(nums) / len(nums) * 0.45
        if mean < 70:
            overall = min(overall, 4.5 + mean / 40.0)
        vals["overall"] = round(max(0.0, min(10.0, overall)), 1)
        return vals


def parse_brand(spec: str) -> tuple[str, str, Path, dict[str, str]]:
    parts = spec.split(":")
    meta = {"platform": "", "camera_pixels": "", "isp_pixels": "", "lens_feature": ""}
    if len(parts) >= 7:
        name, role = parts[0], parts[1]
        meta = {
            "platform": parts[2].strip(),
            "camera_pixels": parts[3].strip(),
            "isp_pixels": parts[4].strip(),
            "lens_feature": parts[5].strip(),
        }
        path = ":".join(parts[6:])
    elif len(parts) >= 3:
        name, role = parts[0], parts[1]
        path = ":".join(parts[2:])
    else:
        raise SystemExit(
            f"--brand 格式应为 name:role:path 或 name:role:平台:摄像头像素:ISP:镜头:path，收到: {spec}"
        )
    p = Path(path).expanduser()
    if not p.is_dir():
        raise SystemExit(f"目录不存在: {p}")
    return name.strip(), role.strip() or "rival", p, meta


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--task", required=True)
    ap.add_argument("--mode", default="arena", choices=["arena", "baseline"])
    ap.add_argument("--task-id", default="")
    ap.add_argument(
        "--brand",
        action="append",
        required=True,
        help="品牌名:角色:目录 或 品牌名:角色:平台:摄像头像素:ISP:镜头:目录",
    )
    ap.add_argument("--no-score", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    brands = [parse_brand(b) for b in args.brand]
    lists = [(name, role, list_images(path), meta) for name, role, path, meta in brands]
    for name, role, files, meta in lists:
        print(f"{name} ({role}): {len(files)} 张")
        if not files:
            raise SystemExit(f"{name} 没有图片")

    n = min(len(files) for _, _, files, _ in lists)
    if args.limit > 0:
        n = min(n, args.limit)
    print(f"对齐屏数: {n}")

    task_id = args.task_id or re.sub(r"\W+", "-", args.task).strip("-").lower()

    for i in range(n):
        samples_meta = []
        files_payload = []
        for bi, (name, role, files, meta) in enumerate(lists):
            fp = files[i]
            scores = {} if args.no_score else rough_scores(fp)
            samples_meta.append(
                {
                    "vendor": name,
                    "role": role,
                    "platform": meta.get("platform") or "",
                    "camera_pixels": meta.get("camera_pixels") or "",
                    "isp_pixels": meta.get("isp_pixels") or "",
                    "lens_feature": meta.get("lens_feature") or "",
                    "device": meta.get("lens_feature") or "",
                    "chip_model": meta.get("platform") or "",
                    "firmware": meta.get("isp_pixels") or "",
                    "image_index": bi,
                    "file_name": fp.name,
                    "scores": scores,
                    "comment": "" if args.no_score else "本地粗评（非 AI 正式分）",
                }
            )
            files_payload.append(("files", (fp.name, fp.read_bytes(), "image/jpeg")))

        payload = {
            "title": f"{args.task} · 第{i + 1}屏",
            "scene": "",
            "lighting": "",
            "environment": "",
            "notes": "由 import_brand_folders.py 按目录导入",
            "source": "folder-import",
            "source_task_id": task_id,
            "screen_index": i,
            "mode": args.mode,
            "ai_summary": "",
            "samples": samples_meta,
        }

        boundary = "----pcbBoundary7MA4YWxkTrZu0gW"
        body = bytearray()
        body.extend(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="payload"\r\n'
                f"Content-Type: application/json\r\n\r\n"
                f"{json.dumps(payload, ensure_ascii=False)}\r\n"
            ).encode("utf-8")
        )
        for _, (fname, content, ctype) in files_payload:
            body.extend(
                (
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="files"; filename="{fname}"\r\n'
                    f"Content-Type: {ctype}\r\n\r\n"
                ).encode("utf-8")
            )
            body.extend(content)
            body.extend(b"\r\n")
        body.extend(f"--{boundary}--\r\n".encode("utf-8"))

        req = urllib.request.Request(
            args.base.rstrip("/") + "/api/comparisons",
            data=bytes(body),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            out = json.loads(resp.read().decode("utf-8"))
        print(f"  screen {i + 1}/{n} -> id={out.get('id')} {out.get('url')}")


if __name__ == "__main__":
    main()
