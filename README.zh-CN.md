# Paper Explainer Skill

[English](README.md) | 中文

**PDF → 个性化、交互式 HTML 教程 — 一条命令搞定。**

一个将学术论文转化为量身定制的交互式导读页面的 skill, 帮助你快速理解论文的背景知识和创新点。
该 skill 会先询问你的阅读目标和背景知识，然后生成一个自包含的 HTML 页面，可在任意浏览器或 IDE 中打开。

## 特性

- **个性化采访** — 生成内容前先询问你的阅读目的、关注焦点、背景知识和期望深度
- **交互式 HTML 输出** — 暗色主题页面，包含侧边栏导航、可折叠章节、分步讲解、标签页、工具提示和图片灯箱
- **完全自包含** — 所有图片以 base64 内联，输出是一个零外部依赖的单 HTML 文件
- **测验环节** — 选择题和开放题，帮助你验证是否真正理解
- **智能 PDF 提取** — 基于 ML 的图像检测（LayoutParser + PubLayNet），不可用时自动回退到启发式检测
- **多语言支持** — 自动根据你的语言生成内容，英文技术术语在首次出现时保留原词

## 演示

### HTML 输出效果

![输出效果示例](figures/cn-example.png)

> 查看 [`example/html/llm/`](example/html/llm/) 目录，其中包含基于 *Attention Is All You Need* 论文生成的完整输出。直接在浏览器中打开 HTML 文件即可体验。

### 交互式采访

Skill 会通过 4 个结构化问题了解你的需求。你的回答会直接影响教程内容——相关章节会被展开、压缩或跳过。

<p align="center">
  <img src="figures/cn-1.png" alt="采访流程：阅读目的" width="80%"><br><br>
  <img src="figures/cn-2.png" alt="采访流程：关注焦点" width="80%"><br><br>
  <img src="figures/cn-3.png" alt="采访流程：确认提交" width="80%">
</p>

## 快速开始

**1. 安装依赖**

```bash
# 系统依赖
brew install poppler          # macOS
# apt-get install poppler-utils  # Linux

# Python 包
pip install -r requirements.txt
```

**2. 将 skill 复制到你的项目中**

```
your-project/
└── .claude/skills/
    └── paper-explainer/
        ├── SKILL.md
        ├── scripts/
        │   ├── extract_pdf_content.py  ← PDF 提取（文字 + 图像 + 表格）
        │   └── bundle_html.py          ← 将图像内联进 HTML
        └── assets/
            └── template.html           ← HTML 设计系统（CSS + JS + 组件）
```

**3. 调用**

```
/paper-explainer
```

或者直接告诉 agent：*"给我讲讲这篇论文"*、*"为这份 PDF 生成一个教程"* 等。

## 使用方法

Skill 由 agent（Claude Code、Cursor 等）调用，遵循三阶段工作流：

1. **阶段 1 — 提取**：运行 `scripts/extract_pdf_content.py` 从 PDF 中提取文字、表格和图像
2. **阶段 2 — 采访**：Agent 询问用户 2-3 个关于关注焦点和背景知识的问题
3. **阶段 3 — HTML 生成**：Agent 基于 `assets/template.html` 构建自包含的 HTML 教程

## 示例

[`example/`](example/) 目录包含一个基于 *Attention Is All You Need* 的完整示例：

```
example/
├── articles/llm/
│   └── Attention Is All You Need.pdf    ← 输入 PDF
└── html/llm/
    ├── attention-is-all-you-need.html   ← 英文输出
    └── attention-is-all-you-need-cn.html ← 中文输出
```

直接在浏览器中打开任一 HTML 文件，即可查看完整的交互式教程。

## 多语言支持

Skill 会自动检测并使用用户的语言，用于采访和生成的 HTML 输出。

- **采访问题**和**教程内容**均以你的语言生成
- **英文技术术语**（算法名、数据集名、公式、专有名词）始终保留原词
- 翻译后的术语首次出现时包含英文原词：`翻译术语 (English term)`

## 依赖安装

### 必需依赖

```bash
pip install -r requirements.txt
# 包含：pymupdf, pdf2image, Pillow, numpy
```

| 包 | 用途 |
|---|------|
| PyMuPDF (`fitz`) | 文字/表格提取、PDF 结构分析 |
| poppler | PDF 页面渲染（正确处理透明和渐变） |
| pdf2image | poppler 渲染的 Python 封装 |
| Pillow | 图像裁剪和处理 |

### 推荐依赖（基于 ML 的图像检测, 提取排版复杂的论文图片效果更好）

```bash
pip install torch
pip install --no-build-isolation 'git+https://github.com/facebookresearch/detectron2.git'
pip install layoutparser
```

| 包 | 用途 |
|---|------|
| torch | 深度学习运行时 |
| detectron2 | 目标检测框架（必须从源码构建） |
| layoutparser | 基于 ML 的文档版面检测，使用 PubLayNet 模型 |

当 layoutparser 不可用时，提取脚本会**自动回退**到基于标题的启发式图像检测。

### LayoutParser 模型配置

PubLayNet 模型（约 330MB）在首次运行时从 HuggingFace **自动下载**，缓存位置为 `~/.cache/layoutparser/PubLayNet/faster_rcnn_R_50_FPN_3x/`。

**已知问题**：layoutparser 内置的模型下载链接（Dropbox）已失效。本提取脚本绕过了这个问题，直接从 HuggingFace 镜像 [`nlpconnect/PubLayNet-faster_rcnn_R_50_FPN_3x`](https://huggingface.co/nlpconnect/PubLayNet-faster_rcnn_R_50_FPN_3x) 下载。如果自动下载失败（例如网络受限），可以手动从该仓库下载 `config.yml` 和 `model_final.pth`，然后通过 `--model-dir` 传入目录：

```bash
mkdir -p ~/.cache/layoutparser/PubLayNet/faster_rcnn_R_50_FPN_3x
cd ~/.cache/layoutparser/PubLayNet/faster_rcnn_R_50_FPN_3x
curl -LO https://huggingface.co/nlpconnect/PubLayNet-faster_rcnn_R_50_FPN_3x/resolve/main/config.yml
curl -LO https://huggingface.co/nlpconnect/PubLayNet-faster_rcnn_R_50_FPN_3x/resolve/main/model_final.pth
```

### 平台说明

- **macOS (Apple Silicon)**：detectron2 必须从源码构建（使用 `--no-build-isolation`）。确保先安装 PyTorch。
- **Linux**：用 `apt-get install poppler-utils` 代替 `brew install poppler`。
- **Python 版本**：推荐 3.10 - 3.12。detectron2 在 3.13+ 上可能有问题。
