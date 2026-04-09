# Paper Explainer Skill

Turn an academic paper PDF into a personalized, interactive HTML tutorial.

The agent interviews the user to understand their focus and knowledge level, then generates a self-contained HTML page with navigation sidebar, collapsible sections, steppers, quizzes, and embedded figures.

## Quick Start

1. Install dependencies (see below)
2. Place this skill directory under your project's `skills/` folder
3. Invoke via `/paper-explainer` or by asking the agent to explain a paper

## Dependencies

### Required

```bash
# System dependency (macOS)
brew install poppler

# Python packages
pip install pymupdf pdf2image Pillow numpy
```

| Package | Purpose |
|---------|---------|
| PyMuPDF (`fitz`) | Text/table extraction, PDF structure analysis |
| poppler | PDF page rendering (correct transparency/gradient handling) |
| pdf2image | Python wrapper for poppler rendering |
| Pillow | Image cropping and processing |
| numpy | Array operations for image processing |

### Recommended (ML-based figure detection)

```bash
pip install torch
pip install --no-build-isolation 'git+https://github.com/facebookresearch/detectron2.git'
pip install layoutparser
```

| Package | Purpose |
|---------|---------|
| torch | Deep learning runtime |
| detectron2 | Object detection framework (must build from source) |
| layoutparser | ML-based document layout detection using PubLayNet model |

The extraction script **automatically falls back** to heuristic caption-based figure detection when layoutparser is unavailable. Both paths use poppler for rendering, so figures are always correct.

### LayoutParser Model Setup

The PubLayNet model (~330MB) is **auto-downloaded** from HuggingFace on first run and cached at `~/.cache/layoutparser/PubLayNet/faster_rcnn_R_50_FPN_3x/`.

**Known issue**: layoutparser's built-in model download links (Dropbox) are broken. The extraction script works around this by downloading directly from the HuggingFace mirror [`nlpconnect/PubLayNet-faster_rcnn_R_50_FPN_3x`](https://huggingface.co/nlpconnect/PubLayNet-faster_rcnn_R_50_FPN_3x). If auto-download fails (e.g. network restrictions), manually download `config.yml` and `model_final.pth` from that repo and pass the directory via `--model-dir`:

```bash
# Manual download example
mkdir -p ~/.cache/layoutparser/PubLayNet/faster_rcnn_R_50_FPN_3x
cd ~/.cache/layoutparser/PubLayNet/faster_rcnn_R_50_FPN_3x
curl -LO https://huggingface.co/nlpconnect/PubLayNet-faster_rcnn_R_50_FPN_3x/resolve/main/config.yml
curl -LO https://huggingface.co/nlpconnect/PubLayNet-faster_rcnn_R_50_FPN_3x/resolve/main/model_final.pth
```

### Platform Notes

- **macOS (Apple Silicon)**: detectron2 must be built from source (`--no-build-isolation`). Ensure PyTorch is installed first.
- **Linux**: `apt-get install poppler-utils` instead of `brew install poppler`.
- **Python version**: 3.10 - 3.12 recommended. detectron2 may have issues on 3.13+.

## Usage

The skill is invoked by an agent (Claude Code, Cursor, etc.) and follows a three-phase workflow:

1. **Phase 1 — Extraction**: Runs `scripts/extract_pdf_content.py` to extract text, tables, and figures from the PDF
2. **Phase 2 — Interview**: Agent asks the user 2-3 questions about their focus and background
3. **Phase 3 — HTML Generation**: Agent builds a self-contained HTML tutorial using `assets/template.html`

### Manual script usage

```bash
# Extract content from a paper (layoutparser auto-detected)
python scripts/extract_pdf_content.py paper.pdf --out-dir output/ --dpi 300

# Bundle HTML with inlined images
python scripts/bundle_html.py output/paper.html
```

### Extraction script options

| Flag | Default | Description |
|------|---------|-------------|
| `--out-dir` | (required) | Output directory for figures + manifest |
| `--dpi` | 200 | Rendering DPI (use 300 for better LP detection) |
| `--model-dir` | `~/.cache/layoutparser/...` | Custom path to layoutparser model files |
| `--lp-threshold` | 0.5 | LayoutParser confidence threshold |
| `--min-size` | 80 | Min pixel size to keep a raster image |
| `--no-summary` | false | Skip generating summary.txt |

## File Structure

```
paper-explainer/
├── SKILL.md                    ← Agent instructions (workflow, prompts, quality bar)
├── paper-explainer_README.md   ← This file (setup, dependencies, usage)
├── scripts/
│   ├── extract_pdf_content.py  ← PDF extraction (text + figures + tables)
│   └── bundle_html.py          ← Inline images into self-contained HTML
└── assets/
    └── template.html           ← HTML design system (CSS + JS + components)
```

## Output

A single self-contained HTML file with:
- Dark-themed responsive design with sidebar navigation
- Embedded paper figures (base64-inlined, no external dependencies)
- Interactive components: collapsibles, steppers, tabs, tooltips, lightbox
- Multiple-choice and open-ended quizzes
- Content written in Simplified Chinese with original English terms preserved
