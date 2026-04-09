#!/usr/bin/env python
"""
Position-aware PDF content extraction.

Extracts text blocks, figures (raster images), and tables from a PDF,
preserving their spatial relationships. Output is an interleaved stream
of elements per page, sorted by vertical position, so the consumer can
see exactly which text surrounds each figure or table.

Figure detection uses layoutparser (PubLayNet Detectron2 model) when
available, with automatic fallback to heuristic caption-based detection.
All figure rendering uses poppler (via pdf2image) for correct handling
of PDFs with transparency, gradients, and blend modes.

Usage:
    python extract_pdf_content.py <pdf_path> --out-dir <dir> [--dpi 200]

Output directory structure:
    <dir>/
    ├── manifest.json       ← lightweight metadata (no image data)
    ├── summary.txt         ← lightweight plain-text for LLM analysis
    ├── fig_p2_0.png        ← individual figure files
    ├── fig_p4_0.png
    └── ...

manifest.json structure:
{
  "pdf_path": "...",
  "total_pages": N,
  "stats": { "text_blocks": N, "figures": N, "tables": N },
  "pages": [
    {
      "page": 1, "width": 612.0, "height": 792.0,
      "elements": [
        { "type": "text",   "bbox": [...], "content": "...", "font_size": 10.0 },
        { "type": "figure", "bbox": [...], "file": "fig_p1_0.png", "label": "Figure 1: ...", "width": W, "height": H },
        { "type": "table",  "bbox": [...], "num_rows": R, "num_cols": C, "html": "<table>..." },
        ...
      ]
    }
  ]
}
"""

import argparse
import io
import json
import re
import sys
import urllib.request
from collections import Counter
from pathlib import Path

import fitz  # PyMuPDF >= 1.23.0
import numpy as np
from PIL import Image
from pdf2image import convert_from_path

_CAPTION_RE = re.compile(r"^(Figure|Fig\.)\s*(\d+)", re.IGNORECASE)
_LABEL_RE = re.compile(r"^(Figure|Fig\.|Table)\s*\d+", re.IGNORECASE)

# PubLayNet label map
_LP_LABEL_MAP = {0: "Text", 1: "Title", 2: "List", 3: "Table", 4: "Figure"}
_LP_EXTRACT_TYPES = {"Figure", "Table"}

# HuggingFace model source (layoutparser's Dropbox links are broken)
_HF_REPO = "nlpconnect/PubLayNet-faster_rcnn_R_50_FPN_3x"
_MODEL_SUBDIR = "PubLayNet/faster_rcnn_R_50_FPN_3x"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _overlap_ratio(rect_a: fitz.Rect, rect_b: fitz.Rect) -> float:
    """Fraction of rect_a's area that overlaps with rect_b."""
    intersection = rect_a & rect_b
    if intersection.is_empty:
        return 0.0
    a_area = rect_a.get_area()
    return intersection.get_area() / a_area if a_area > 0 else 0.0


def _dominant_font_size(block: dict) -> float:
    """Most common font size (weighted by char count) in a text block."""
    sizes: list[float] = []
    for line in block.get("lines", []):
        for span in line.get("spans", []):
            sz = round(span.get("size", 0), 1)
            text = span.get("text", "").strip()
            if text:
                sizes.extend([sz] * len(text))
    if not sizes:
        return 0.0
    return Counter(sizes).most_common(1)[0][0]


def _block_text(block: dict) -> str:
    """Plain text from a dict-format text block, joining lines."""
    lines = []
    for line in block.get("lines", []):
        spans_text = "".join(span.get("text", "") for span in line.get("spans", []))
        lines.append(spans_text)
    return "\n".join(lines).strip()


def _build_table_html(rows: list[list]) -> str:
    """Convert extracted table rows into an HTML <table> string."""
    if not rows:
        return ""
    header, body = rows[0], rows[1:]
    parts = [
        "<thead><tr>"
        + "".join(f"<th>{cell or ''}</th>" for cell in header)
        + "</tr></thead>",
        "<tbody>",
    ]
    for row in body:
        parts.append(
            "<tr>" + "".join(f"<td>{cell or ''}</td>" for cell in row) + "</tr>"
        )
    parts.append("</tbody>")
    return "<table class='paper-table'>" + "".join(parts) + "</table>"


# ---------------------------------------------------------------------------
# Poppler rendering (correct transparency / gradient handling)
# ---------------------------------------------------------------------------

# Page render cache: (pdf_path, 1-indexed page_num, dpi) → PIL.Image
_PAGE_RENDER_CACHE: dict[tuple[str, int, int], Image.Image] = {}


def _render_page_poppler(pdf_path: str, page_num: int, dpi: int) -> Image.Image:
    """Render a single PDF page via poppler (pdf2image), with caching."""
    key = (pdf_path, page_num, dpi)
    if key not in _PAGE_RENDER_CACHE:
        images = convert_from_path(pdf_path, dpi=dpi,
                                   first_page=page_num, last_page=page_num)
        _PAGE_RENDER_CACHE[key] = images[0]
    return _PAGE_RENDER_CACHE[key]


def _screenshot_region(page, bbox, *, dpi: int = 200,
                       pdf_path: str = "") -> bytes | None:
    """Render a page region at given DPI via poppler; return PNG bytes or None."""
    try:
        page_num = page.number + 1  # pdf2image uses 1-indexed pages
        img = _render_page_poppler(pdf_path, page_num, dpi)

        # Convert PDF-point bbox to pixel coordinates
        scale = dpi / 72.0
        x0, y0, x1, y1 = bbox[:4]
        px0 = max(int(x0 * scale), 0)
        py0 = max(int(y0 * scale), 0)
        px1 = min(int(x1 * scale), img.width)
        py1 = min(int(y1 * scale), img.height)

        cropped = img.crop((px0, py0, px1, py1))
        buf = io.BytesIO()
        cropped.save(buf, format="PNG")
        return buf.getvalue()
    except Exception:
        return None


# ---------------------------------------------------------------------------
# LayoutParser model loading
# ---------------------------------------------------------------------------

def _default_model_dir() -> Path:
    return Path.home() / ".cache" / "layoutparser" / _MODEL_SUBDIR


def _ensure_model(model_dir: Path) -> tuple[str, str]:
    """Ensure model config and weights exist. Download from HuggingFace if needed."""
    config_path = model_dir / "config.yml"
    model_path = model_dir / "model_final.pth"

    if config_path.exists() and model_path.exists():
        return str(config_path), str(model_path)

    model_dir.mkdir(parents=True, exist_ok=True)
    base_url = f"https://huggingface.co/{_HF_REPO}/resolve/main"

    if not config_path.exists():
        print(f"[extract_pdf_content] Downloading config.yml from {_HF_REPO}...")
        urllib.request.urlretrieve(f"{base_url}/config.yml", str(config_path))

    if not model_path.exists():
        print(f"[extract_pdf_content] Downloading model_final.pth (~330MB) from {_HF_REPO}...")
        urllib.request.urlretrieve(f"{base_url}/model_final.pth", str(model_path))

    return str(config_path), str(model_path)


def _load_lp_model(model_dir: Path | None = None, threshold: float = 0.5):
    """Try to load layoutparser PubLayNet model. Return None if unavailable."""
    try:
        import layoutparser as lp
    except ImportError:
        print("[extract_pdf_content] layoutparser not installed, "
              "using heuristic figure detection", file=sys.stderr)
        return None

    if model_dir is None:
        model_dir = _default_model_dir()

    try:
        config_path, model_path = _ensure_model(model_dir)
    except Exception as e:
        print(f"[extract_pdf_content] Cannot download model ({e}), "
              f"using heuristic figure detection", file=sys.stderr)
        return None

    try:
        model = lp.Detectron2LayoutModel(
            config_path=config_path,
            model_path=model_path,
            extra_config=["MODEL.ROI_HEADS.SCORE_THRESH_TEST", threshold],
            label_map=_LP_LABEL_MAP,
        )
        print(f"[extract_pdf_content] LayoutParser model loaded from {model_dir}")
        return model
    except Exception as e:
        print(f"[extract_pdf_content] Cannot load model ({e}), "
              f"using heuristic figure detection", file=sys.stderr)
        return None


# ---------------------------------------------------------------------------
# Figure detection: layoutparser (primary)
# ---------------------------------------------------------------------------

def _detect_figures_layoutparser(page, page_image: Image.Image, lp_model,
                                 table_rects: list[fitz.Rect], *,
                                 dpi: int = 200, pdf_path: str = "",
                                 ) -> list[dict]:
    """Detect figures and tables using layoutparser ML model.

    Returns a list of figure/table elements with _png_bytes.
    """
    img_array = np.array(page_image)
    layout = lp_model.detect(img_array)

    scale = dpi / 72.0
    elements = []

    for block in layout:
        if block.type not in _LP_EXTRACT_TYPES:
            continue

        # Convert pixel bbox back to PDF points
        pdf_x0 = block.block.x_1 / scale
        pdf_y0 = block.block.y_1 / scale
        pdf_x1 = block.block.x_2 / scale
        pdf_y1 = block.block.y_2 / scale
        pdf_bbox = (pdf_x0, pdf_y0, pdf_x1, pdf_y1)

        # Skip Figures only if a table covers most of the figure's area
        # (i.e., the "figure" is really just a table). Don't skip when the
        # figure merely contains a small embedded table.
        det_rect = fitz.Rect(pdf_bbox)
        if block.type == "Figure":
            if any(_overlap_ratio(det_rect, tr) > 0.85 for tr in table_rects):
                continue

        # Crop from the poppler-rendered page image (pixel coords)
        pad = 15
        px0 = max(int(block.block.x_1) - pad, 0)
        py0 = max(int(block.block.y_1) - pad, 0)
        px1 = min(int(block.block.x_2) + pad, img_array.shape[1])
        py1 = min(int(block.block.y_2) + pad, img_array.shape[0])

        cropped = page_image.crop((px0, py0, px1, py1))
        buf = io.BytesIO()
        cropped.save(buf, format="PNG")

        elem = {
            "type": "figure",
            "bbox": [round(x, 1) for x in pdf_bbox],
            "ext": "png",
            "width": px1 - px0,
            "height": py1 - py0,
            "detection": "layoutparser",
            "lp_type": block.type,
            "lp_score": round(block.score, 3),
            "_png_bytes": buf.getvalue(),
        }

        # For LP-detected Tables, mark as fallback_for_table if they overlap
        # with a PyMuPDF table that was already extracted as structured HTML
        if block.type == "Table":
            if any(_overlap_ratio(det_rect, tr) > 0.5 for tr in table_rects):
                continue  # Already captured as structured table — skip
            elem["fallback_for_table"] = True

        elements.append(elem)

    return elements


# ---------------------------------------------------------------------------
# Figure detection: heuristic fallback (caption-based)
# ---------------------------------------------------------------------------

def _is_body_text(elem: dict, *, min_font: float = 8.5, min_len: int = 40) -> bool:
    """Heuristic: is this element a body-text paragraph (not a figure label)?"""
    if elem["type"] != "text":
        return False
    return elem["font_size"] >= min_font and len(elem["content"]) >= min_len


def _is_section_header(elem: dict) -> bool:
    if elem["type"] != "text":
        return False
    return elem["font_size"] >= 10.0


def _is_figure_stop(elem: dict, all_remove: set[int], idx: int) -> bool:
    """Should the walk stop at this element?"""
    if idx in all_remove:
        return False  # skip, don't stop
    if _is_body_text(elem) or _is_section_header(elem):
        return True
    if elem["type"] == "text" and _CAPTION_RE.match(elem["content"]):
        return True
    if elem["type"] == "figure" and not elem.get("fallback_for_table"):
        return True
    return False


def _is_figure_label(elem: dict, all_remove: set[int], idx: int) -> bool:
    """Is this element a figure label (small text / embedded table)?"""
    if idx in all_remove:
        return False
    if elem["type"] == "text":
        return not _is_body_text(elem) and not _is_section_header(elem)
    if elem["type"] == "table":
        return True  # small tables embedded in figures
    return False


def _merge_raster_fragments(elements: list[dict], page, *, dpi: int = 200,
                            pdf_path: str = "") -> list[dict]:
    """Merge raster image fragments that belong to the same composite figure."""
    raster_indices: list[int] = []
    caption_indices: list[tuple[int, int]] = []

    for i, elem in enumerate(elements):
        if (elem["type"] == "figure"
                and "_png_bytes" in elem
                and not elem.get("vector_figure")
                and not elem.get("fallback_for_table")):
            raster_indices.append(i)
        elif elem["type"] == "text":
            m = _CAPTION_RE.match(elem["content"])
            if m:
                caption_indices.append((i, int(m.group(2))))

    if len(raster_indices) < 2 or not caption_indices:
        return elements

    MAX_DIST = 200
    caption_to_rasters: dict[int, list[int]] = {}

    for ri in raster_indices:
        fig_y = (elements[ri]["bbox"][1] + elements[ri]["bbox"][3]) / 2
        best_cap_idx = -1
        best_dist = float("inf")

        for ci, _fig_num in caption_indices:
            cap_y = (elements[ci]["bbox"][1] + elements[ci]["bbox"][3]) / 2
            dist = abs(fig_y - cap_y)
            if dist < best_dist:
                best_dist = dist
                best_cap_idx = ci
            elif dist == best_dist and cap_y > fig_y:
                best_cap_idx = ci

        if best_cap_idx >= 0 and best_dist <= MAX_DIST:
            caption_to_rasters.setdefault(best_cap_idx, []).append(ri)

    page_width = page.rect.width
    page_height = page.rect.height
    indices_to_remove: set[int] = set()
    new_elements: list[dict] = []

    for cap_idx, raster_list in caption_to_rasters.items():
        if len(raster_list) < 2:
            continue

        bboxes = [elements[ri]["bbox"] for ri in raster_list]
        union_x0 = max(min(b[0] for b in bboxes) - 2, 0)
        union_y0 = max(min(b[1] for b in bboxes) - 2, 0)
        union_x1 = min(max(b[2] for b in bboxes) + 2, page_width)
        union_y1 = min(max(b[3] for b in bboxes) + 2, page_height)

        if (union_y1 - union_y0) > page_height * 0.6:
            continue

        union_bbox = (union_x0, union_y0, union_x1, union_y1)
        png_bytes = _screenshot_region(page, union_bbox, dpi=dpi, pdf_path=pdf_path)
        if not png_bytes:
            continue

        indices_to_remove.update(raster_list)
        new_elements.append({
            "type": "figure",
            "bbox": [round(x, 1) for x in union_bbox],
            "ext": "png",
            "width": int((union_x1 - union_x0) * dpi / 72),
            "height": int((union_y1 - union_y0) * dpi / 72),
            "merged_fragments": len(raster_list),
            "_png_bytes": png_bytes,
        })

    if not indices_to_remove:
        return elements

    result = [e for i, e in enumerate(elements) if i not in indices_to_remove]
    result.extend(new_elements)
    result.sort(key=lambda e: (round(e["bbox"][1]), round(e["bbox"][0])))
    return result


def _detect_vector_figures(elements: list[dict], page, *, dpi: int = 200,
                           pdf_path: str = "") -> list[dict]:
    """Detect vector-drawn figures by analysing caption positions (fallback)."""
    captions: list[tuple[int, int, dict]] = []
    for i, elem in enumerate(elements):
        if elem["type"] != "text":
            continue
        m = _CAPTION_RE.match(elem["content"])
        if m:
            captions.append((i, int(m.group(2)), elem))

    if not captions:
        return elements

    page_width = page.rect.width
    page_height = page.rect.height
    all_remove: set[int] = set()
    new_figures: list[dict] = []

    for cap_idx, fig_num, caption in captions:
        cap_bbox = caption["bbox"]
        indices_in_figure: list[int] = []
        boundary_bottom_of_stop: float | None = None
        boundary_top_of_stop: float | None = None

        cap_x0, cap_x1 = cap_bbox[0], cap_bbox[2]

        def _h_overlaps(elem: dict) -> bool:
            return elem["bbox"][2] > cap_x0 and elem["bbox"][0] < cap_x1

        # ── Backward walk (figure ABOVE caption) ──────────────────────
        for j in range(cap_idx - 1, -1, -1):
            prev = elements[j]
            if prev["bbox"][1] < 65:
                boundary_bottom_of_stop = 65
                break
            if not _h_overlaps(prev):
                continue
            if _is_figure_stop(prev, all_remove, j):
                boundary_bottom_of_stop = prev["bbox"][3]
                break
            if j in all_remove:
                continue
            if _is_figure_label(prev, all_remove, j):
                indices_in_figure.append(j)

        direction = "above"

        # ── Forward walk (figure BELOW caption) ───────────────────────
        if not indices_in_figure:
            for j in range(cap_idx + 1, len(elements)):
                nxt = elements[j]
                if nxt["bbox"][3] > page_height - 30:
                    boundary_top_of_stop = page_height - 30
                    break
                if not _h_overlaps(nxt):
                    continue
                if _is_figure_stop(nxt, all_remove, j):
                    boundary_top_of_stop = nxt["bbox"][1]
                    break
                if j in all_remove:
                    continue
                if _is_figure_label(nxt, all_remove, j):
                    indices_in_figure.append(j)
            direction = "below"

        if not indices_in_figure:
            continue

        label_x0 = min(elements[j]["bbox"][0] for j in indices_in_figure)
        label_x1 = max(elements[j]["bbox"][2] for j in indices_in_figure)

        fig_x0 = max(min(label_x0, cap_bbox[0]) - 8, 0)
        fig_x1 = min(max(label_x1, cap_bbox[2]) + 8, page_width)

        if direction == "above":
            label_y0 = min(elements[j]["bbox"][1] for j in indices_in_figure)
            fig_top = max((boundary_bottom_of_stop or label_y0) + 2, 0)
            fig_bottom = cap_bbox[1] - 2
        else:
            label_y1 = max(elements[j]["bbox"][3] for j in indices_in_figure)
            fig_top = cap_bbox[3] + 2
            fig_bottom = min((boundary_top_of_stop or label_y1) - 2, page_height)

        if fig_bottom <= fig_top:
            continue
        if (fig_bottom - fig_top) < 30 or (fig_x1 - fig_x0) < 30:
            continue

        fig_bbox = (fig_x0, fig_top, fig_x1, fig_bottom)
        png_bytes = _screenshot_region(page, fig_bbox, dpi=dpi, pdf_path=pdf_path)
        if not png_bytes:
            continue

        all_remove.update(indices_in_figure)

        fig_rect = fitz.Rect(fig_bbox)
        for j, elem in enumerate(elements):
            if j in all_remove or j == cap_idx:
                continue
            if elem["type"] in ("table", "figure"):
                if _overlap_ratio(fitz.Rect(elem["bbox"]), fig_rect) > 0.8:
                    all_remove.add(j)

        new_figures.append({
            "type": "figure",
            "bbox": [round(x, 1) for x in fig_bbox],
            "ext": "png",
            "width": int((fig_bbox[2] - fig_bbox[0]) * dpi / 72),
            "height": int((fig_bbox[3] - fig_bbox[1]) * dpi / 72),
            "vector_figure": True,
            "_png_bytes": png_bytes,
        })

    # ── Fallback: orphaned captions ───────────────────────────────────
    handled_captions = {cap_idx for cap_idx, _, _ in captions
                        if any(j in all_remove for j in range(max(0, cap_idx - 15), cap_idx))
                        or cap_idx in all_remove}
    for cap_idx, fig_num, caption in captions:
        if cap_idx in handled_captions:
            continue

        cap_bbox = caption["bbox"]

        top_boundary = 65.0
        for j in range(cap_idx - 1, -1, -1):
            prev = elements[j]
            if j in all_remove:
                continue
            if _is_body_text(prev) or _is_section_header(prev):
                top_boundary = prev["bbox"][3]
                break
            if prev["type"] == "text" and _CAPTION_RE.match(prev["content"]):
                top_boundary = prev["bbox"][3]
                break

        fig_top = top_boundary + 2
        fig_bottom = cap_bbox[1] - 2

        if fig_bottom - fig_top < 30:
            continue

        fig_x0 = cap_bbox[0]
        fig_x1 = cap_bbox[2]
        for j, elem in enumerate(elements):
            if elem["type"] == "figure" and not elem.get("fallback_for_table"):
                if (elem["bbox"][1] >= fig_top - 5 and elem["bbox"][3] <= fig_bottom + 5):
                    fig_x0 = min(fig_x0, elem["bbox"][0])
                    fig_x1 = max(fig_x1, elem["bbox"][2])

        fig_x0 = max(fig_x0 - 5, 0)
        fig_x1 = min(fig_x1 + 5, page_width)

        fig_bbox = (fig_x0, fig_top, fig_x1, fig_bottom)
        if (fig_x1 - fig_x0) < 30:
            continue

        png_bytes = _screenshot_region(page, fig_bbox, dpi=dpi, pdf_path=pdf_path)
        if not png_bytes:
            continue

        fig_rect = fitz.Rect(fig_bbox)
        for j, elem in enumerate(elements):
            if j in all_remove:
                continue
            if elem["type"] == "figure" and not elem.get("fallback_for_table"):
                if _overlap_ratio(fitz.Rect(elem["bbox"]), fig_rect) > 0.5:
                    all_remove.add(j)

        new_figures.append({
            "type": "figure",
            "bbox": [round(x, 1) for x in fig_bbox],
            "ext": "png",
            "width": int((fig_x1 - fig_x0) * dpi / 72),
            "height": int((fig_bottom - fig_top) * dpi / 72),
            "vector_figure": True,
            "_png_bytes": png_bytes,
        })

    if not all_remove and not new_figures:
        return elements

    result = [e for i, e in enumerate(elements) if i not in all_remove]
    result.extend(new_figures)
    result.sort(key=lambda e: (round(e["bbox"][1]), round(e["bbox"][0])))
    return result


# ---------------------------------------------------------------------------
# Per-page extraction
# ---------------------------------------------------------------------------

def extract_page(page, page_num: int, *, min_size: int = 80, dpi: int = 200,
                 pdf_path: str = "", lp_model=None,
                 page_image: Image.Image | None = None) -> dict:
    """Extract all content elements from a single page as an interleaved stream."""
    elements: list[dict] = []

    # ── 1. Tables (extract first so we know their regions) ──────────────
    page_tables = page.find_tables()
    table_rects: list[fitz.Rect] = []

    for tab_idx, table in enumerate(page_tables.tables):
        t_rect = fitz.Rect(table.bbox)
        table_rects.append(t_rect)

        rows = table.extract()
        if not rows or (len(rows) == 1 and len(rows[0]) <= 1):
            png_bytes = _screenshot_region(page, table.bbox, dpi=dpi, pdf_path=pdf_path)
            if png_bytes:
                elements.append({
                    "type": "figure",
                    "bbox": [round(x, 1) for x in table.bbox],
                    "ext": "png",
                    "width": int(t_rect.width * dpi / 72),
                    "height": int(t_rect.height * dpi / 72),
                    "fallback_for_table": True,
                    "_png_bytes": png_bytes,
                })
        else:
            elements.append({
                "type": "table",
                "bbox": [round(x, 1) for x in table.bbox],
                "num_rows": len(rows),
                "num_cols": len(rows[0]) if rows else 0,
                "html": _build_table_html(rows),
            })

    # ── 2. Text blocks (excluding table regions) ─────────────────────────
    text_dict = page.get_text("dict", sort=True)
    for block in text_dict.get("blocks", []):
        if block.get("type") != 0:
            continue

        block_rect = fitz.Rect(block["bbox"])
        if any(_overlap_ratio(block_rect, tr) > 0.5 for tr in table_rects):
            continue

        content = _block_text(block)
        if not content:
            continue

        elements.append({
            "type": "text",
            "bbox": [round(x, 1) for x in block["bbox"]],
            "content": content,
            "font_size": _dominant_font_size(block),
        })

    # ── 3. Figures — layoutparser (primary) or heuristic (fallback) ──────
    if lp_model is not None and page_image is not None:
        # ML-based detection: layoutparser + poppler
        lp_figures = _detect_figures_layoutparser(
            page, page_image, lp_model, table_rects,
            dpi=dpi, pdf_path=pdf_path,
        )
        elements.extend(lp_figures)
    else:
        # Heuristic fallback: raster extraction + caption-based vector detection
        seen_xrefs: set[int] = set()
        for img_info in page.get_image_info(xrefs=True):
            xref = img_info.get("xref", 0)
            if xref == 0 or xref in seen_xrefs:
                continue

            bbox = img_info.get("bbox")
            if not bbox:
                continue

            rendered_w = bbox[2] - bbox[0]
            rendered_h = bbox[3] - bbox[1]
            if rendered_w < min_size or rendered_h < min_size:
                continue

            img_rect = fitz.Rect(bbox)
            if any(_overlap_ratio(img_rect, tr) > 0.5 for tr in table_rects):
                continue

            seen_xrefs.add(xref)

            try:
                base_image = page.parent.extract_image(xref)
            except Exception:
                continue
            if not base_image:
                continue

            elements.append({
                "type": "figure",
                "bbox": [round(x, 1) for x in bbox],
                "ext": base_image["ext"],
                "width": base_image["width"],
                "height": base_image["height"],
                "_png_bytes": base_image["image"],
            })

    # ── 4. Sort by position: top→bottom, left→right ──────────────────────
    elements.sort(key=lambda e: (round(e["bbox"][1]), round(e["bbox"][0])))

    # ── 5. Heuristic-only post-processing (skip when LP is active) ───────
    if lp_model is None:
        elements = _merge_raster_fragments(elements, page, dpi=dpi, pdf_path=pdf_path)
        elements = _detect_vector_figures(elements, page, dpi=dpi, pdf_path=pdf_path)

    return {
        "page": page_num + 1,
        "width": round(page.rect.width, 1),
        "height": round(page.rect.height, 1),
        "elements": elements,
    }


# ---------------------------------------------------------------------------
# Label extraction
# ---------------------------------------------------------------------------

def _assign_figure_labels(pages: list[dict]) -> None:
    """Assign a label to each figure from the nearest caption text block."""
    for page_data in pages:
        elements = page_data["elements"]
        for i, elem in enumerate(elements):
            if elem["type"] != "figure":
                continue

            fig_y_center = (elem["bbox"][1] + elem["bbox"][3]) / 2
            best_label = None
            best_dist = float("inf")

            for j, other in enumerate(elements):
                if other["type"] != "text":
                    continue
                if not _LABEL_RE.match(other["content"]):
                    continue
                other_y_center = (other["bbox"][1] + other["bbox"][3]) / 2
                dist = abs(fig_y_center - other_y_center)
                if dist < best_dist:
                    best_dist = dist
                    best_label = other["content"][:150]

            elem["label"] = best_label


# ---------------------------------------------------------------------------
# Summary (lightweight text for LLM analysis phase)
# ---------------------------------------------------------------------------

def _write_summary(pages: list[dict], stats: dict, pdf_path: str, out_dir: Path) -> Path:
    """Write a lightweight plain-text summary for the LLM analysis phase."""
    lines: list[str] = []
    name = Path(pdf_path).stem
    lines.append(
        f"=== Paper: {name} | Pages: {len(pages)} "
        f"| Text: {stats['text_blocks']} | Figs: {stats['figures']} "
        f"| Tables: {stats['tables']} ==="
    )
    lines.append("")

    for page_data in pages:
        lines.append(f"--- Page {page_data['page']} ---")
        for elem in page_data["elements"]:
            if elem["type"] == "text":
                lines.append(f"[TEXT] {elem['content']}")
            elif elem["type"] == "figure":
                label = elem.get("label") or "unlabeled"
                fname = elem.get("file", "?")
                lines.append(f"[FIGURE] {fname} | Label: {label}")
            elif elem["type"] == "table":
                nr, nc = elem.get("num_rows", 0), elem.get("num_cols", 0)
                html = elem.get("html", "")
                headers = ""
                if "<th>" in html:
                    import re as _re
                    ths = _re.findall(r"<th>(.*?)</th>", html)
                    if ths:
                        headers = " | Headers: " + ", ".join(
                            h.strip() for h in ths if h.strip()
                        )
                lines.append(f"[TABLE] {nr}x{nc}{headers}")
        lines.append("")

    summary_path = out_dir / "summary.txt"
    summary_path.write_text("\n".join(lines), encoding="utf-8")
    return summary_path


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Position-aware PDF content extraction")
    parser.add_argument("pdf_path", help="Path to the input PDF")
    parser.add_argument("--out-dir", required=True,
                        help="Output directory for manifest.json and figure files")
    parser.add_argument("--dpi", type=int, default=200,
                        help="Screenshot DPI for figures (default: 200)")
    parser.add_argument("--min-size", type=int, default=80,
                        help="Min rendered width/height (px) to keep a raster image (default: 80)")
    parser.add_argument("--no-summary", action="store_true",
                        help="Skip generating summary.txt (lightweight analysis file)")
    parser.add_argument("--model-dir", default=None,
                        help="Directory containing layoutparser model files")
    parser.add_argument("--lp-threshold", type=float, default=0.5,
                        help="LayoutParser confidence threshold (default: 0.5)")
    args = parser.parse_args()

    # ── Validate input file ───────────────────────────────────────────
    pdf_path = Path(args.pdf_path)
    if not pdf_path.exists():
        print(f"[ERROR] File not found: {args.pdf_path}", file=sys.stderr)
        sys.exit(1)
    if pdf_path.stat().st_size == 0:
        print(f"[ERROR] File is empty (0 bytes): {args.pdf_path}", file=sys.stderr)
        sys.exit(1)

    # ── Open PDF ──────────────────────────────────────────────────────
    try:
        doc = fitz.open(args.pdf_path)
    except Exception as e:
        print(f"[ERROR] Cannot open PDF: {e}", file=sys.stderr)
        sys.exit(2)

    if doc.page_count == 0:
        doc.close()
        print(f"[ERROR] PDF has 0 pages: {args.pdf_path}", file=sys.stderr)
        sys.exit(2)

    if doc.is_encrypted and not doc.authenticate(""):
        doc.close()
        print(f"[ERROR] PDF is encrypted and cannot be opened: {args.pdf_path}",
              file=sys.stderr)
        sys.exit(2)

    # ── Load layoutparser model (graceful fallback if unavailable) ────
    model_dir = Path(args.model_dir) if args.model_dir else None
    lp_model = _load_lp_model(model_dir, threshold=args.lp_threshold)

    # ── Pre-render pages via poppler (if LP is active) ────────────────
    page_images: list[Image.Image] | None = None
    if lp_model is not None:
        print(f"[extract_pdf_content] Pre-rendering {doc.page_count} pages "
              f"at {args.dpi} DPI via poppler...")
        page_images = convert_from_path(args.pdf_path, dpi=args.dpi)

    # ── Extract ───────────────────────────────────────────────────────
    try:
        pages = []
        for i in range(len(doc)):
            page_img = page_images[i] if page_images else None
            pages.append(extract_page(
                doc[i], i,
                min_size=args.min_size, dpi=args.dpi,
                pdf_path=args.pdf_path, lp_model=lp_model,
                page_image=page_img,
            ))
    except Exception as e:
        doc.close()
        _PAGE_RENDER_CACHE.clear()
        print(f"[ERROR] Extraction failed: {e}", file=sys.stderr)
        sys.exit(3)
    doc.close()
    _PAGE_RENDER_CACHE.clear()

    stats = {
        "text_blocks": sum(1 for p in pages for e in p["elements"] if e["type"] == "text"),
        "figures": sum(1 for p in pages for e in p["elements"]
                       if e["type"] == "figure" and not e.get("fallback_for_table")),
        "tables": sum(1 for p in pages for e in p["elements"] if e["type"] == "table"),
        "table_fallbacks": sum(1 for p in pages for e in p["elements"]
                               if e.get("fallback_for_table")),
    }

    # ── Sanity check ──────────────────────────────────────────────────
    if stats["text_blocks"] == 0:
        print(f"[ERROR] Extracted 0 text blocks from {len(pages)} pages. "
              f"The PDF may be scanned-image-only or corrupted.",
              file=sys.stderr)
        sys.exit(4)

    # ── Assign labels to figures ──────────────────────────────────────
    _assign_figure_labels(pages)

    # ── Write output directory ────────────────────────────────────────
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    fig_counter: dict[int, int] = {}  # page_num → next index

    for page_data in pages:
        page_num = page_data["page"]
        fig_counter[page_num] = 0

        for elem in page_data["elements"]:
            if "_png_bytes" not in elem:
                continue

            idx = fig_counter[page_num]
            fig_counter[page_num] = idx + 1
            ext = elem.get("ext", "png")
            filename = f"fig_p{page_num}_{idx}.{ext}"

            (out_dir / filename).write_bytes(elem.pop("_png_bytes"))
            elem["file"] = filename

    # ── Write manifest ────────────────────────────────────────────────
    detection_mode = "layoutparser" if lp_model is not None else "heuristic"
    manifest = {
        "pdf_path": args.pdf_path,
        "total_pages": len(pages),
        "detection_mode": detection_mode,
        "stats": stats,
        "pages": pages,
    }

    manifest_path = out_dir / "manifest.json"
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    # ── Write summary (lightweight text for analysis phase) ─────
    if not args.no_summary:
        summary_path = _write_summary(pages, stats, args.pdf_path, out_dir)
        summary_kb = summary_path.stat().st_size / 1024
        print(f"[extract_pdf_content] summary.txt: {summary_kb:.0f} KB")

    print(f"[extract_pdf_content] [{detection_mode}] "
          f"{stats['text_blocks']} text blocks, "
          f"{stats['figures']} figures, {stats['tables']} tables, "
          f"{stats['table_fallbacks']} table fallbacks "
          f"across {len(pages)} pages → {out_dir}/")


if __name__ == "__main__":
    main()
