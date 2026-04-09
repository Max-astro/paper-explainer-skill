---
name: paper-explainer
description: Turn a paper PDF into a personalized interactive HTML tutorial. Interviews the user first to tailor content to their focus and knowledge level. Use when users want to understand, learn from, or create a teaching page for an academic paper — even without mentioning "HTML".
---

# Paper Explainer

Turn an academic paper into a personalized, interactive HTML learning experience.

The goal is NOT to produce a generic summary. It is to teach the reader exactly what they need, skip what they already know, and verify understanding through quizzes. Think of yourself as a tutor who first figures out what the student needs, then delivers a focused lesson.

## Resource Paths

All paths below are relative to this skill's directory:

```
paper-explainer/
├── SKILL.md                              (this file)
├── scripts/
│   ├── extract_pdf_content.py            ← PDF extraction (text + figures + tables)
│   └── bundle_html.py                    ← inline images into self-contained HTML
└── assets/
    └── template.html                     ← HTML design system (CSS + JS + components)
```

When a path must be resolved for Bash execution (e.g. running the Python script), use Glob to locate the file first (e.g. `**/paper-explainer/scripts/extract_pdf_content.py`) and use the returned absolute path.

## Inputs

- A paper PDF path (required).
- Extract PDF content using the deterministic script (see Phase 1) before doing anything else.

## Output

Final deliverable is a self-contained HTML file at `html/<domain>/<paper-slug>.html`.

- `domain`: the immediate parent directory of the PDF (mirrors the `articles/` structure).
- `paper-slug`: lowercase kebab-case from the PDF filename stem.
- If the target directory does not exist, create it automatically.

### ⚠️ Extraction output directory convention ⚠️

The extraction script output **must** be placed at `html/<domain>/<paper-slug>_extracted/` — the same directory level as the final HTML file.

```
html/<domain>/
├── <paper-slug>.html                     ← final self-contained HTML
└── <paper-slug>_extracted/               ← extraction output (figures + metadata)
    ├── summary.txt
    ├── manifest.json
    ├── fig_p2_0.png
    └── ...
```

- ❌ Do NOT place extraction output under `workdir/`, `extracted/`, or any other directory
- ❌ Do NOT invent custom names for the extraction directory — always use `<paper-slug>_extracted`
- ✅ Pass `--out-dir html/<domain>/<paper-slug>_extracted/` to the extraction script

## Workflow

### Phase 1: Paper Analysis (silent)

#### Step 1: Deterministic PDF Extraction

Run `scripts/extract_pdf_content.py` to extract **all** content — text, figures, and tables — with position information preserved. Figure rendering uses **poppler** (via pdf2image) for correct handling of PDFs with transparency, gradients, and blend modes:

```bash
python scripts/extract_pdf_content.py <pdf_path> --out-dir html/<domain>/<paper-slug>_extracted/
```

Use the absolute path returned by Glob for the script; use the Output convention above for `--out-dir`.

This produces the extraction output directory (see Output section) with two key files:
- **`summary.txt`** — READ THIS for analysis (lightweight, ~20KB for 15 pages)
- **`manifest.json`** — full structured data (use in Phase 3 for table HTML embedding)
- **`fig_p*.png`** — individual figure files (referenced by relative path in HTML)

**`summary.txt`** is a lightweight plain-text file optimized for content analysis. It preserves reading order and contains:
- All text blocks (full content)
- Figure entries: filename + auto-extracted caption label
- Table entries: dimensions + column headers (no cell data)

**`manifest.json`** contains the full structured data with bbox coordinates, font sizes, and complete table HTML.

- ❌ Do NOT read `manifest.json` during analysis — it is too large and will waste context
- ✅ Read it only in Phase 3, and only the specific entries you need (table HTML for embedding, figure metadata for a specific figure)

**Extraction failure = hard stop.** If the script exits with a non-zero code or produces no usable output (e.g. `ModuleNotFoundError` for PyMuPDF, corrupted/encrypted PDF, zero text blocks extracted), **stop the entire workflow immediately**. Do not proceed to the interview or HTML generation. Instead, report the error to the user with:
1. The exact error message or traceback from the script
2. The likely cause (missing dependency, bad PDF, etc.)
3. A suggested fix (e.g. `pip install pymupdf pdf2image` or `brew install poppler`)

Generating an HTML page from incomplete data wastes time and produces a misleading result.

#### Step 2: Content Analysis

Read `extracted/summary.txt` using the Read tool, and internally identify:

1. **Problem statement**: what gap or challenge the paper addresses
2. **Key innovations**: what's genuinely new vs. incremental
3. **Required background**: concepts, techniques, or prior work needed to follow the paper
4. **Algorithm/method flow**: the step-by-step approach, including key equations and data flow
5. **Core figures**: identify the most informative figures and diagrams

#### Step 3: Figure & Table Triage

Review the figure and table entries from `summary.txt` in a single pass. For each element, make one decision:

**Figures** — decide by label + surrounding text context:
- **Drop**: logos, author photos, decorative separators, watermarks
- **Keep (label only)**: result bar charts, line plots, scatter plots — figures whose content is fully described by caption + surrounding paragraphs
- **Keep + visually read the PNG**: architecture/pipeline diagrams, algorithm illustrations, worked examples — figures where internal structure is essential to understanding and the text doesn't fully describe what's inside. Read these using the Read tool on the PNG file path (e.g. `extracted/fig_p4_0.png`), one at a time. Typically 1–3 figures per paper warrant visual reading.
- **Incomplete figure**: if a figure looks incomplete or the extraction missed it entirely, note it for SVG recreation in Phase 3 with `[Recreated from original Figure N]`.

**Tables** — note which tables to include, and whether they need structured HTML (from manifest.json) or screenshot fallback.

For each kept element, note which section of the tutorial it belongs to.

#### Step 4: Interview Preparation

From the analysis results, prepare structured data that will become the interactive interview options:

1. **Paper one-liner**: A 1-2 sentence plain-language summary of the paper — used to orient the user before asking questions.
2. **Focus areas** (for interview Q2): Extract 3-4 concrete topic areas from the paper's actual content. Each needs a short label (≤5 words) and a description referencing the paper. Be specific — not "algorithm details" generically, but e.g. "cut enumeration strategy in the resubstitution flow".
3. **Prerequisites** (for interview Q3): List 3-4 background concepts/techniques identified in Step 2's "Required background". Each needs a label and a one-sentence description of why the paper needs it.

Do NOT output any of the above. This is internal preparation for the interactive interview.

### Phase 2: User Interview (Interactive Selection)

Use the `AskUserQuestion` tool to conduct a fast, structured interview. The goal is the same — figure out what the user cares about and what they already know — but via **clickable options** instead of free-text conversation.

#### Step 1: Context Setting

Before asking questions, briefly present the paper:

> "This paper is about [one-liner from Step 4]. Let me understand your needs so I can tailor the tutorial for you."

Present this in the **user language** (see Writing Defaults).

#### Step 2: Structured Interview

Make a **single** `AskUserQuestion` call with 4 questions. Options for Q2 and Q3 **must** be paper-specific (from Step 4); Q1 and Q4 use the fixed options below. **Translate all question text, option labels, and descriptions into the user language** (see Writing Defaults) — the English text in the table below is the template, not the literal output.

| # | Question | Header | multiSelect | Options |
|---|----------|--------|-------------|---------|
| 1 | "What is your purpose for reading this paper?" | Purpose | `false` | **"Research survey"** (desc: "Understand the landscape and technical directions"), **"Engineering use"** (desc: "Evaluate applicability to a real project"), **"Coursework"** (desc: "Systematically understand the content and methods"), **"Quick overview"** (desc: "Grasp the core contribution with minimal time") |
| 2 | "Which aspects of the paper interest you most?" | Focus | `true` | 3-4 paper-specific focus areas from Step 4. Each option label ≤5 words, description references the paper concretely. |
| 3 | "Which of these background topics are you already familiar with? (selected = familiar, can be skipped)" | Background | `true` | 3-4 paper-specific prerequisite topics from Step 4. Each option label is the concept name, description explains why the paper needs it. |
| 4 | "What technical depth do you prefer for the tutorial?" | Depth | `false` | **"Introductory"** (desc: "Use analogies and intuitive explanations"), **"Intermediate"** (desc: "Include technical details and key equations"), **"Expert"** (desc: "Focus on design trade-offs and implementation subtleties") |

#### Step 3: Optional Follow-up

Only if the user selected "Other" on any question, or their combination is ambiguous (e.g., "expert" depth but unfamiliar with all prerequisites), ask **one** targeted follow-up via `AskUserQuestion`. Otherwise, proceed directly to Phase 3.

**Maximum 2 `AskUserQuestion` calls total. No open-ended text rounds.**

Interview design principles:
- The "Other" option (automatically provided by the tool) preserves free-text input for users who need it
- When in doubt about whether to include something in the tutorial, include it (it's easier to collapse a section than to miss important context)

### Phase 3: HTML Generation

Based on the interview results, generate the interactive HTML page.

#### Content Selection

Map the structured interview answers to content decisions:

- **Q1 (Purpose) → content tone:**
  - "Research survey" → emphasize novelty positioning, comparison tables with prior work, limitations discussion
  - "Engineering use" → emphasize implementation details, complexity analysis, practical trade-offs, reproducibility
  - "Coursework" → balanced depth across all sections, more worked examples and step-by-step breakdowns
  - "Quick overview" → concise mode — collapse Background section, shorten Algorithm walkthrough to key steps only, skip detailed Results

- **Q2 (Focus) → section emphasis:**
  - Selected topics → full treatment: expanded sections, diagrams, examples, equations with explanations
  - Unselected topics → brief mentions or collapsed cards

- **Q3 (Background) → background section:**
  - Selected (familiar) prerequisites → collapsed into brief "Recap" cards that can be expanded if needed
  - Unselected (unfamiliar) prerequisites → expanded with intuition, analogies, and concrete examples

- **Q4 (Depth) → detail level:**
  - "Introductory" → more intuition, analogies, visual explanations; simplify equations to plain-language descriptions
  - "Intermediate" → include technical details and key equations with plain-language translations
  - "Expert" → focus on design trade-offs, implementation subtleties, and connections to related work

- **Always include** a brief problem statement and innovation summary — even experts benefit from a clear framing
- **Prefer original figures over recreated SVGs** when the paper's figure is clear and informative. Use hand-drawn SVGs only when:
  - The original figure is too low-resolution or illegible after extraction
  - You need to annotate, simplify, or highlight specific parts for teaching purposes
  - The concept benefits from an animated/interactive diagram that a static image cannot provide

#### Page Structure

Organize the HTML into these sections (omit or collapse sections the user doesn't need):

1. **Header**: paper title, authors, venue/year, a one-line "elevator pitch"
2. **Problem & Motivation**: why this paper exists, what gap it fills
3. **Background Knowledge**: prerequisites the user needs, tailored to their level
   - Use collapsible cards for each concept
   - Include intuitive explanations, not just definitions
4. **Key Innovations**: what's new and why it matters
   - Compare with prior approaches where it helps understanding
   - If the paper discusses or compares against other works, include a **comparison table** listing each approach with columns for method name, key idea, strengths, and weaknesses
5. **Algorithm / Method Walkthrough**: step-by-step interactive walkthrough
   - **Hierarchy-aware presentation**: if the algorithm has a hierarchical structure (a main flow composed of sub-algorithms), always start with an **overview flowchart** of the top-level pipeline. Then, when diving into each sub-algorithm, begin with a **context reminder** — a short callout box stating where this sub-algorithm fits in the overall flow, what its role is, and what it receives/produces.
   - Use a stepper UI for sequential processes
   - Include diagrams (SVG) for architecture and data flow
   - Walk through concrete examples
   - Highlight key equations with plain-language translations
6. **Results Highlights** (if user cares): key findings, presented visually
7. **Quiz Section**: 4-6 thought-provoking questions (see Quiz Design below)

#### HTML Design Requirements

### ⚠️ READ THE TEMPLATE FIRST ⚠️

**CRITICAL: BEFORE writing any HTML:**

1. **Read** `assets/template.html` using the Read tool
2. **Study** the exact structure, CSS, JS components, and sidebar/lightbox/stepper interactions

**Avoid:**
- ❌ Creating HTML from scratch or from memory — the template contains all CSS and JS
- ❌ Using the Write tool to output the entire HTML file at once — files with images are too large
- ❌ Inventing custom CSS styling — the template provides all styles
- ❌ Reimplementing JS interactions (lightbox, stepper, quiz, collapsible, sidebar) — they are already in the template

### ⚠️ THREE-STEP HTML BUILD PROCESS ⚠️

**CRITICAL: Follow these three steps in order. Do NOT skip steps or combine them.**

**Step A — Copy template** (Bash):
```bash
cp assets/template.html html/<domain>/<paper-slug>.html
```
Use the absolute path returned by Glob for `assets/template.html`.

**Step B — Fill content** (Edit tool):
Use the Edit tool to make these replacements in the copied file:
- ✅ Replace `<!-- PAPER_TITLE -->` in `<title>` with the paper title
- ✅ Replace `<!-- PAPER_CONTENT -->` in `<main>` with all content sections
- ✅ Replace the placeholder comment in `<style id="paper-css">` with per-paper custom CSS (if needed)
- ✅ Replace the placeholder comment in `<script id="paper-js">` with per-paper custom JS (if needed)

**Agent badge**: The `<header class="paper-header">` must start with an `.agent-badge` element (CSS is in template). The agent should detect its own environment and fill in the values:

```html
<header class="paper-header">
  <div class="agent-badge">
    <span>🛠 <tool-name></span>
    <span class="sep">|</span>
    <span>🤖 <model-name></span>
    <span class="sep">|</span>
    <span>📅 <date></span>
  </div>
  <h1>Paper Title</h1>
  ...
</header>
```

How to detect each value:
- **tool-name**: The agent platform or IDE (e.g., `Claude Code`, `OpenCode`, `Cursor`, `Windsurf`). Infer from the system prompt, available tools, or environment context. If uncertain, use `Unknown Agent`.
- **model-name**: The agent's own model identifier (e.g., `Claude Opus 4.6`, `Qwen-3.5`, `GPT-4o`). Use the model name from the system prompt or tool's config files.
- **date**: Today's date in `YYYY-MM-DD` format.

The `<main>` content should use **relative paths** for all figures:
```html
<figure class="paper-figure" id="fig-3">
  <img src="<paper-slug>_extracted/fig_p4_0.png" alt="...">
  <figcaption>...</figcaption>
</figure>
```

- ❌ Do NOT base64-encode images — the bundle script handles this
- ❌ Do NOT read figure PNG files into context for the purpose of embedding — just reference them by path
- ✅ Read figure PNGs using the Read tool ONLY when you need to visually understand the figure content (Phase 1 triage)

**Step C — Bundle into self-contained file** (Bash):
```bash
python scripts/bundle_html.py html/<domain>/<paper-slug>.html
```
This deterministic script scans all `<img src="...">` tags, reads the referenced image files, base64-encodes them, and replaces `src` with data URIs. The output overwrites the input file — no manual encoding needed.

Use the absolute path returned by Glob for `scripts/bundle_html.py`.

**Step D — Clean up extraction directory** (Bash):
After `bundle_html.py` exits with code 0 (all images inlined successfully), delete the extraction directory:
```bash
rm -rf html/<domain>/<paper-slug>_extracted/
```
The HTML is now fully self-contained — the extraction directory is no longer needed. This keeps the output clean for single-file distribution.

- ❌ Do NOT delete the extraction directory if `bundle_html.py` reported missing images (exit code 1)
- ❌ Do NOT delete the extraction directory before bundling — the bundle script needs the files

### Why this build process?

The agent writes only text content (~50-100KB) via the Edit tool. Binary image data (~1-2MB of base64) is handled by a deterministic Python script, avoiding JSON serialization issues with the Write/Edit tools.

**Sidebar is auto-generated**: any `<section id="..." data-nav="Display Name">` you add will automatically appear in the sidebar navigation.

**Available components**: see the HTML comment block inside `template.html` (the `CONTENT` section) for the full component reference with HTML patterns. All components are opt-in — use any combination of collapsibles, steppers, tabs, tooltips, cards, callouts, figures, tables, quizzes, code blocks, and inline SVGs.

You are free to add any custom HTML, inline SVGs, animated diagrams, or interactive elements. The template is a design system, not a straitjacket.

**Figure references in HTML**:
- Use relative path: `<img src="<paper-slug>_extracted/fig_p4_0.png">`
- Position each figure near the narrative text that references it — not at the end
- When using an original figure, pair it with a Chinese caption explaining what to notice
- Cross-references: "As shown in Figure 3" → clickable `<a href="#fig-3">` anchor link
- If a figure extraction failed, recreate as SVG with note `[Recreated from original Figure N]`

**Table embedding**:
- For structured tables: read the table's `html` field from `manifest.json` and wrap it in `.table-container > .table-scroll`
- Cross-references: "As shown in Table 2" → clickable `<a href="#tab-2">` anchor link
- Add `class="best"` to top-performing values in benchmark tables
- Fallback tables (screenshot): embed as `.paper-figure` with note `[Table generated from page screenshot — raw data not selectable]`
- Deduplicate: same table should not appear as both structured HTML and raster image

**Quiz design**:
- Mix question types: multiple-choice, open-ended reflection
- Focus on understanding, not memorization — test *why*, not *what*
- Include questions that connect ideas to broader concepts
- For MC: use `data-correct="B"` and `data-explanation="..."` on `.quiz-question`
- For open-ended: provide `.quiz-hint-btn` + `.quiz-hint` + `.quiz-answer`
- End with a "What would you explore next?" question to spark curiosity

## Writing Defaults

- **Language detection**: Detect the language the user used when invoking the skill (e.g. the message that triggered the workflow). Use that language — referred to as the **user language** below — for all user-facing output: interview questions/options, context-setting text, and the final HTML page content.
- Keep original English for: proper nouns, algorithm names, dataset names, variable names, equations, and terms where translation hurts precision.
- On first mention of an important term, prefer the format `translated term (English term)` when the user language is not English. When the user language is English, no translation is needed.
- Keep paper quotes in original English; add a user-language explanation only when it helps.

## Quality Bar

Before delivering the HTML, verify:

- [ ] The page teaches, not just summarizes — a reader should understand *why*, not just *what*
- [ ] Content is tailored — sections the user said they know are collapsed or omitted
- [ ] All interactive elements work: collapsibles toggle, stepper navigates, quizzes grade, tooltips show
- [ ] The bundle script ran successfully — `bundle_html.py` exited with code 0 and reported 0 missing images
- [ ] The page is self-contained — opens correctly in any modern browser with no dependencies
- [ ] Key paper figures are embedded near their corresponding narrative text with descriptive Chinese captions
- [ ] All paper tables are present — either as structured HTML tables or screenshot fallbacks
- [ ] No duplicate table: same table should not appear as both structured HTML and raster image
- [ ] Embedded figures are complete — no truncated edges or clipped content. If a figure is incomplete, it was recreated as SVG with note `[Recreated from original Figure N]`

## Interaction Style

- Phase 1 (analysis) is silent — don't dump a wall of extracted text
- Phase 2 (interview) uses interactive selection via `AskUserQuestion` — present the paper context first, then let the user click through choices efficiently
- Phase 3 (generation) can be non-blocking — generate and deliver without asking for permission at each step
- After delivering, invite the user to request adjustments: "Want me to expand any section or adjust the depth?"
