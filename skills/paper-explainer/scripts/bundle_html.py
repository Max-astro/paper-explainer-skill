#!/usr/bin/env python3
"""
Bundle an HTML file into a self-contained version by inlining images.

Scans for <img src="relative/path.png"> tags (skipping data: URIs and
absolute URLs), reads the referenced image files from disk, base64-encodes
them, and replaces the src attribute with a data URI.

Usage:
    python bundle_html.py <html_path> [-o <output_path>]

If -o is omitted, the original file is overwritten with the bundled version.
"""

import argparse
import base64
import mimetypes
import re
import sys
from pathlib import Path

# Match <img ... src="..." ...> — capture the src value.
# Handles single and double quotes around the src value.
_IMG_SRC_RE = re.compile(
    r"""(<img\s[^>]*?\bsrc\s*=\s*)(["'])((?:(?!\2).)+)\2""",
    re.IGNORECASE | re.DOTALL,
)


def _is_relative_file_path(src: str) -> bool:
    """True if src is a relative file path (not a data URI or URL)."""
    if src.startswith(("data:", "http://", "https://", "//")):
        return False
    return True


def _mime_for(path: Path) -> str:
    mime, _ = mimetypes.guess_type(str(path))
    return mime or "application/octet-stream"


def bundle(html_path: Path, output_path: Path) -> dict:
    """Bundle images in an HTML file. Returns stats dict."""
    html_dir = html_path.parent
    text = html_path.read_text(encoding="utf-8")

    stats = {"found": 0, "inlined": 0, "missing": 0, "skipped": 0}

    def replace_src(match: re.Match) -> str:
        prefix = match.group(1)   # <img ... src=
        quote = match.group(2)    # " or '
        src = match.group(3)      # the path

        if not _is_relative_file_path(src):
            stats["skipped"] += 1
            return match.group(0)

        stats["found"] += 1
        img_path = (html_dir / src).resolve()

        if not img_path.is_file():
            print(f"  [WARN] Image not found: {src} (resolved: {img_path})",
                  file=sys.stderr)
            stats["missing"] += 1
            return match.group(0)

        mime = _mime_for(img_path)
        b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
        data_uri = f"data:{mime};base64,{b64}"

        stats["inlined"] += 1
        size_kb = img_path.stat().st_size / 1024
        print(f"  [OK] {src} ({size_kb:.0f} KB) -> data URI")

        return f"{prefix}{quote}{data_uri}{quote}"

    result = _IMG_SRC_RE.sub(replace_src, text)
    output_path.write_text(result, encoding="utf-8")
    return stats


def main():
    parser = argparse.ArgumentParser(
        description="Bundle HTML by inlining relative image paths as base64 data URIs"
    )
    parser.add_argument("html_path", help="Path to the HTML file")
    parser.add_argument("-o", "--output", default=None,
                        help="Output path (default: overwrite input file)")
    args = parser.parse_args()

    html_path = Path(args.html_path)
    if not html_path.is_file():
        print(f"[ERROR] File not found: {args.html_path}", file=sys.stderr)
        sys.exit(1)

    output_path = Path(args.output) if args.output else html_path

    print(f"[bundle_html] Processing: {html_path}")
    stats = bundle(html_path, output_path)

    print(f"[bundle_html] Done: {stats['inlined']} images inlined, "
          f"{stats['missing']} missing, {stats['skipped']} skipped (data URIs/URLs)")

    if stats["missing"] > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
