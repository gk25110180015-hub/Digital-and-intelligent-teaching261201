"""Structural source parsing and editable line-level board planning."""
from dataclasses import dataclass
import hashlib
import re
import unicodedata

from .ingest_figures import figure_blocks, image_element


@dataclass
class Block:
    role: str
    body: str
    math: bool = False
    review: str = ""
    source: str = ""
    level: int = 0
    figure_reference: str = ""


MATH_ENVS = (
    "equation", "align", "alignat", "aligned", "gather", "gathered", "multline",
    "matrix", "pmatrix", "bmatrix", "Bmatrix", "vmatrix", "Vmatrix",
    "cases", "array", "split", "displaymath",
)
MATH_START = re.compile(r"\\begin\{(" + "|".join(MATH_ENVS) + r")(\*?)\}")
MATH_DELIM = re.compile(r"(?<!\\)(\$\$|\$|\\\[|\\\()")
DISPLAY_START = re.compile(r"(?<!\\)(\$\$|\\\[|\\begin\{(?:" + "|".join(MATH_ENVS) + r")\*?\})")
LATEX_STRUCT = re.compile(
    r"\\(?:part|chapter|section|subsection|subsubsection|paragraph)\*?(?:\[[^\]]*\])?\{"
    r"|\\(?:begin|end)\{[^{}]+\}|\\(?:item|newpage|pagebreak|par)\b")
ENV_KIND = {"theorem":"theorem", "lemma":"theorem", "corollary":"theorem",
            "definition":"definition", "example":"example", "proof":"proof",
            "enumerate":"list_item", "itemize":"list_item", "description":"list_item",
            "quote":"quote", "quotation":"quote", "figure":"figure", "figure*":"figure"}


def _close_brace(text, start):
    depth = 1
    for index in range(start, len(text)):
        if text[index] in "{}" and (index == 0 or text[index - 1] != "\\"):
            depth += 1 if text[index] == "{" else -1
            if not depth:
                return index
    return -1


def _display_block(src, match):
    token = match.group()
    env = MATH_START.fullmatch(token)
    end_token = r"\end{" + env.group(1) + env.group(2) + "}" if env else ("$$" if token == "$$" else r"\]")
    end = src.find(end_token, match.end())
    if end == -1:
        return Block("unparsed_source", src[match.start():], review="数学环境缺少结束符"), len(src)
    end_pos = end + len(end_token)
    raw = src[match.start():end_pos]
    value = src[match.end():end].strip()
    if env and env.group(1) not in ("equation", "displaymath"):
        value = raw
    return Block("formula", value, True, source=raw), end_pos


def _markdown(source):
    lines = source.splitlines(keepends=True)
    result, paragraph, index = [], [], 0
    def flush():
        if paragraph:
            result.append(Block("paragraph", " ".join(paragraph)))
            paragraph.clear()
    while index < len(lines):
        line = lines[index].strip()
        index += 1
        fenced = re.match(r"^(`{3,}|~{3,})", line)
        if fenced:
            flush()
            marker = fenced.group()
            collected = []
            while index < len(lines) and not re.match(re.escape(marker[0]) + "{"+str(len(marker))+",}\\s*$", lines[index].strip()):
                collected.append(lines[index].rstrip("\n"))
                index += 1
            closed = index < len(lines)
            index += int(closed)
            result.append(Block("code", "\n".join(collected), review="" if closed else "代码块缺少结束标记"))
        elif not line:
            flush()
        elif line == "---page---":
            flush()
            result.append(Block("page_break", ""))
        elif DISPLAY_START.search(line):
            flush()
            joined = "".join(lines[index-1:])
            match = DISPLAY_START.search(joined)
            prefix = joined[:match.start()].strip()
            if prefix:
                result.append(Block("paragraph", prefix))
            formula, end = _display_block(joined, match)
            result.append(formula)
            line_end = joined.find("\n", end)
            if line_end == -1:
                line_end = len(joined)
            suffix = joined[end:line_end].strip()
            if suffix:
                # May contain further math spans; parse as a normal mixed paragraph.
                result.append(Block("paragraph", suffix))
            index += joined[:line_end].count("\n")
        elif re.match(r"^#{1,6}\s+", line):
            flush()
            marker, title = line.split(None, 1)
            result.append(Block("title" if len(marker) == 1 else "subheading", title, level=len(marker)))
        elif re.match(r"^(?:[-*+]\s+|\d+[.)]\s+|>\s*)", line):
            flush()
            role = "quote" if line.startswith(">") else "list_item"
            result.append(Block(role, line.lstrip("> ").strip() if role == "quote" else line))
        else:
            paragraph.append(line)
    flush()
    return result


def _tex(data):
    # Retain definitions and preamble for review when they affect the document.
    data = re.sub(r"(?<!\\)%[^\n]*", "", data)
    pre, marker, body = data.partition(r"\begin{document}")
    result = []
    if marker:
        macro = re.search(r"\\(?:newcommand|renewcommand|providecommand|def|DeclareMathOperator)\b", pre)
        if macro:
            result.append(Block("macro_definitions", pre[macro.start():].strip(), review="自定义宏需核对展开结果"))
        data = body.partition(r"\end{document}")[0]
    roles = []
    def add_paragraphs(raw):
        for chunk in re.split(r"\n\s*\n", raw):
            if roles and roles[-1]=="figure":
                chunk = re.sub(r"\\centering\b", "", chunk)
                chunk = re.sub(r"\\caption\{([^{}]+)\}", r"\1", chunk)
                chunk = re.sub(r"\\label\{[^{}]+\}", "", chunk)
            value = " ".join(chunk.split())
            if value:
                result.append(Block(roles[-1] if roles else "paragraph", value))
    pos = 0
    while pos < len(data):
        struct = LATEX_STRUCT.search(data, pos)
        display = DISPLAY_START.search(data, pos)
        if display and (not struct or display.start() <= struct.start()):
            add_paragraphs(data[pos:display.start()])
            block, pos = _display_block(data, display)
            result.append(block)
            continue
        if not struct:
            add_paragraphs(data[pos:])
            break
        add_paragraphs(data[pos:struct.start()])
        token, pos = struct.group(), struct.end()
        if token.startswith(r"\begin{"):
            env = token[7:-1]
            if env in ENV_KIND:
                roles.append(ENV_KIND[env])
                if env in ("figure","figure*"):
                    placement = re.match(r"\s*\[[htbpH!]+\]",data[pos:])
                    if placement:
                        pos += placement.end()
            else:
                closing = r"\end{" + env + "}"
                end = data.find(closing, pos)
                pos = len(data) if end == -1 else end + len(closing)
                result.append(Block("diagram_reference" if env == "tikzpicture" else "unparsed_source",
                                    data[struct.start():pos], review=f"保留 {env} 源码，请提供可核对的图像或转写"))
        elif token.startswith(r"\end{"):
            if roles and token[5:-1] in ENV_KIND:
                roles.pop()
        elif token.endswith("{"):
            end = _close_brace(data, pos)
            if end == -1:
                result.append(Block("unparsed_source", data[struct.start():], review="标题花括号未闭合"))
                break
            level = 1 if token.startswith((r"\section", r"\chapter", r"\part")) else 2
            result.append(Block("title" if level == 1 else "subheading", data[pos:end], level=level))
            pos = end + 1
        elif token in (r"\newpage", r"\pagebreak"):
            result.append(Block("page_break", ""))
    return result


def _plain(source):
    result = []
    for line in source.splitlines():
        for segment in re.findall(r"[^。！？]+[。！？]?|[。！？]", line.strip()):
            segment = segment.strip()
            if not segment:
                continue
            # Preserve original wording alongside a proposal for unambiguous short expressions.
            square = re.fullmatch(r"([a-zA-Z0-9]+)\s*的(平方|立方)[。.]?", segment)
            quotient = re.fullmatch(r"([a-zA-Z0-9]+)\s*除以\s*([a-zA-Z0-9]+)[。.]?", segment)
            integral = re.fullmatch(r"对\s*(.+?)\s*从\s*([\d.-]+)\s*到\s*([\d.-]+)\s*关于\s*([a-zA-Z])\s*积分[。.]?", segment)
            if square:
                formula = f"{square[1]}^{{{2 if square[2]=='平方' else 3}}}"
            elif quotient:
                formula = r"\frac{" + quotient[1] + "}{" + quotient[2] + "}"
            elif integral:
                expr, lo, hi, variable = integral.groups()
                formula = r"\int_{" + lo + "}^{" + hi + "}" + expr + r"\,\mathrm{d}" + variable
            elif re.fullmatch(r"[a-zA-Z0-9_^=+*/{}()\[\]¼½<>.,\\\s-]+", segment) and re.search(r"[=^]", segment):
                formula = segment
            else:
                formula = None
            if formula:
                result.append(Block("formula", formula, True, review="请确认数学表达式和分镜", source=segment))
            else:
                role = "solution" if segment.startswith(("解：", "证明", "步骤")) else "paragraph"
                result.append(Block(role, segment, review="请确认内容分段、公式转写和书写顺序"))
    return result


def _spans(block):
    if block.math or block.role in ("code", "unparsed_source", "macro_definitions", "diagram_reference"):
        return [(block.body, block.math, block.review)]
    text = block.body
    spans = []
    pos = 0
    while match := MATH_DELIM.search(text, pos):
        if pos < match.start():
            spans.append((text[pos:match.start()], False, block.review))
        token = match.group()
        closing = {r"\(":r"\)", r"\[":r"\]"}.get(token, token)
        end = re.search(r"(?<!\\)" + re.escape(closing), text[match.end():])
        if not end:
            spans.append((text[match.start():], False, "数学环境缺少结束符"))
            return spans
        end_pos = match.end() + end.start()
        spans.append((text[match.end():end_pos], True, block.review))
        pos = end_pos + len(closing)
    if pos < len(text):
        tail = text[pos:]
        reason = block.review
        if re.search(r"\\[A-Za-z]+|!\[[^\]]*\]\(", tail):
            reason = "保留原始指令或图片引用，需确认可见内容"
        spans.append((tail, False, reason))
    return spans


# Restrict free-text proposals to complete arithmetic chains. Dates, phone numbers,
# hyphenated identifiers, and prose remain copied as text unless clearly mathematical.
_OPERAND = r"(?:[0-9]+(?:\.[0-9]+)?|[A-Za-z])"
_ARITHMETIC = re.compile(r"(?<![A-Za-z0-9_./-])"+_OPERAND+
                         r"(?:[ \t]*[+*/^=<>-][ \t]*"+_OPERAND+
                         r")+(?![A-Za-z0-9_./-])")


def _plain_spans(block):
    for text, math, reason in _spans(block):
        if math or block.role in ("code","unparsed_source"):
            yield text,math,reason
            continue
        pos = 0
        for m in _ARITHMETIC.finditer(text):
            expr = m.group()
            calculation = re.search(r"(?:计算|求值|等于|结果为)\s*$",text[:m.start()])
            if not re.search(r"[=+*^<>]",expr) and not calculation:
                continue
            if pos < m.start():
                yield text[pos:m.start()],False,reason
            yield expr,True,"请核对从原文提取的数学表达式"
            pos = m.end()
        if pos < len(text):
            yield text[pos:],False,reason


def _measure(text, fontsize, math=False):
    if math:
        visible = re.sub(r"\\(?:left|right|mathrm|frac|dfrac|tfrac|begin|end)\b|[{}_^]", "", text)
        visible = re.sub(r"\\[a-zA-Z]+", "∫", visible)
        return max(34, round(len(visible) * fontsize * .62) + 12)
    return round(sum(1.05 if unicodedata.east_asian_width(c) in "WFA" else .63 for c in text) * fontsize)


def source_pages(path, root):
    source = path.read_text(encoding="utf-8-sig")
    ext = path.suffix.lower()
    kind, blocks = ("latex", _tex(source)) if ext in (".tex", ".latex") else (
        ("plain_text", _plain(source)) if ext == ".txt" else ("markdown", _markdown(source)))
    if kind in ("markdown","latex"):
        blocks = list(figure_blocks(blocks,kind))
    return layout_blocks(path, root, kind, blocks)


def layout_blocks(path, root, kind, blocks):
    """Shared board layout for parsed source and a reviewed model-assisted plan."""
    if not blocks:
        raise ValueError(f"输入文件没有可书写内容 {path.name}")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
    src = path.relative_to(root).as_posix()
    pages = []
    def page():
        pages.append({"page_id": f"p_{digest}_{len(pages)+1}", "source_file": src,
                      "source_type": kind, "canvas": {"width": 1920, "height": 1080, "background": "#ffffff"},
                      "elements": []})
    page()
    y = 74
    for bindex, block in enumerate(blocks, 1):
        if block.role == "page_break":
            if pages[-1]["elements"]:
                page()
                y = 74
            continue
        if block.role=="image_reference":
            elements = pages[-1]["elements"]
            figure = image_element(block,path,root,y,len(elements)+1,bindex)
            if figure:
                _,top,_,bottom = figure["bbox"]
                if bottom>1007 and elements:
                    page()
                    y = 74
                    figure["id"],figure["reading_order"] = "e001",1
                    figure["bbox"][1],figure["bbox"][3] = y,y+(bottom-top)
                pages[-1]["elements"].append(figure)
                y = figure["bbox"][3]+22
                continue
            block = Block("unparsed_source",block.source,
                          review="图片缺失、格式不支持或不在源文件目录。请提供本地 PNG/JPEG 等图片后重新计划。",
                          source=block.source)
        heading = block.role in ("title", "subheading")
        font = (72 if block.level == 1 else 56) if heading else 44
        left = 130 if block.role in ("list_item", "quote") else 90
        right = 1828
        x = left
        line = []
        def commit():
            nonlocal y, x
            if not line:
                return
            height = max(row[3] for row in line)
            if y + height > 1007 and pages[-1]["elements"]:
                page()
                y = 74
            for text, is_math, reason, _, x0, x1 in line:
                elements = pages[-1]["elements"]
                n = len(elements) + 1
                el = {"id": f"e{n:03}", "type": "math" if is_math else "text",
                      "semantic_role": block.role, "heading_level": block.level,
                      "source_block": bindex, "source_text": block.source or block.body,
                      "source_region": None, "content": text, "bbox": [x0, y, x1, y+height],
                      "style": {"font_size": font, "color": "#173761" if heading else "#172c42"},
                      "reading_order": n, "confidence": 1. if not reason else .5,
                      "human_approved": False, "needs_human_review": bool(reason) or kind == "plain_text",
                      "animation_level": "stroke_template" if is_math else "glyph_outline",
                      "pause_after": .38 if x1 == line[-1][5] else .08}
                if is_math:
                    el["source_tex"] = text
                    try:
                        from .vector_parser import parse_math, VectorFallback
                        try:
                            parse_math(text)
                        except VectorFallback as exc:
                            el["needs_human_review"] = True
                            reason = str(exc)
                    except ImportError:
                        pass
                if reason:
                    el["review_reason"] = reason
                elements.append(el)
            y += height + 14
            x = left
            line.clear()
        spans = _plain_spans(block) if kind=="plain_text" else _spans(block)
        for text, math, review in spans:
            if not text:
                continue
            if math:
                matrix_rows = text.count(r"\\") + 1
                tall = any(key in text for key in (r"\frac", r"\sqrt", r"\int", r"\sum", r"\begin", "_", "^"))
                h = min(880, (130 if tall else 83) * matrix_rows)
                width = min(right-left, max(120, _measure(text, font, True)))
                if block.math:
                    width = right-left
                if x + width > right:
                    commit()
                line.append((text, True, review, h, x, x + width))
                x += width + 7
            else:
                # Keep complete text runs together until the next math span or explicit line break.
                for raw_i, raw in enumerate(text.split("\n")):
                    if raw_i:
                        commit()
                    current = ""
                    for char in raw:
                        if current and x + _measure(current + char, font) > right:
                            w = max(1, min(right-x, _measure(current, font)))
                            line.append((current, False, review, int(font*1.35), x, x+w))
                            commit()
                            current = ""
                        if not current and x + _measure(char, font) > right:
                            commit()
                        current += char
                    if current.strip():
                        w = max(1, min(right-x, _measure(current, font)))
                        line.append((current, False, review, int(font*1.35), x, x+w))
                        x += w + 7
        commit()
        y += 18 if heading else 8
    return [p for p in pages if p["elements"]]
