#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Generate lightweight 300x300 JPEG thumbnails in common/thumbs/ for all images in common/images/.
Uses macOS built-in `sips` in parallel, skipping up-to-date thumbnails unless --force is specified.
"""

import argparse
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
IMAGES_DIR = os.path.join(BASE_DIR, "common", "images")
THUMBS_DIR = os.path.join(BASE_DIR, "common", "thumbs")
THUMB_SIZE = "300"
JPEG_QUALITY = "80"


def generate_one(src_path, dst_path, force=False):
    if not force and os.path.exists(dst_path):
        if os.path.getmtime(dst_path) >= os.path.getmtime(src_path) and os.path.getsize(dst_path) > 0:
            return "skipped"

    subprocess.run(
        [
            "sips",
            "-Z", THUMB_SIZE,
            "-s", "format", "jpeg",
            "-s", "formatOptions", JPEG_QUALITY,
            src_path,
            "--out", dst_path,
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return "generated"


def main():
    parser = argparse.ArgumentParser(description="Generate thumbnails for common/images/")
    parser.add_argument("--force", action="store_true", help="Regenerate all thumbnails")
    parser.add_argument("--workers", type=int, default=8, help="Parallel worker count")
    args = parser.parse_args()

    os.makedirs(THUMBS_DIR, exist_ok=True)

    files = sorted(f for f in os.listdir(IMAGES_DIR) if f.lower().endswith(".png"))
    if not files:
        print("No PNG files found in", IMAGES_DIR)
        return

    t0 = time.time()
    counts = {"generated": 0, "skipped": 0, "failed": 0}

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {}
        for f in files:
            stem = os.path.splitext(f)[0]
            src = os.path.join(IMAGES_DIR, f)
            dst = os.path.join(THUMBS_DIR, f"{stem}.jpg")
            futures[pool.submit(generate_one, src, dst, args.force)] = f

        for fut in as_completed(futures):
            fname = futures[fut]
            try:
                status = fut.result()
                counts[status] += 1
            except Exception as e:
                counts["failed"] += 1
                print(f"[ERROR] {fname}: {e}", file=sys.stderr)

    # Calculate total size
    thumb_files = [os.path.join(THUMBS_DIR, f) for f in os.listdir(THUMBS_DIR) if f.endswith(".jpg")]
    total_bytes = sum(os.path.getsize(p) for p in thumb_files)
    elapsed = time.time() - t0
    print(
        f"Done in {elapsed:.1f}s | generated={counts['generated']}, "
        f"skipped={counts['skipped']}, failed={counts['failed']} | "
        f"total thumbs={len(thumb_files)}, size={total_bytes / 1024 / 1024:.2f} MB"
    )
    if counts["failed"] > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
