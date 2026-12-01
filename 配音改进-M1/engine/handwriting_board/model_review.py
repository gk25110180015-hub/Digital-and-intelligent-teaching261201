"""Optional model-assisted transcription/planning. Every proposal requires review."""
import base64
import hashlib
import io
import json
import math
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image

from .ingest_sources import Block, _markdown, layout_blocks


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _default_chat(model, messages, timeout):
    key = os.environ.get("BOARD_API_KEY", "").strip()
    if not key:
        raise ValueError("使用模型需要设置 BOARD_API_KEY")
    base = os.environ.get("BOARD_BASE_URL", "https://oneapi.advancedsolver.com/v1").strip().rstrip("/")
    if not base.endswith("/chat/completions"):
        base += "/chat/completions"
    target = urlsplit(base)
    if target.scheme not in {"https", "http"} or not target.hostname or target.username or target.password or target.query or target.fragment:
        raise ValueError("BOARD_BASE_URL 应为兼容 API 基地址或 chat/completions 地址")
    body = {"model": model, "messages": messages}
    request = urllib.request.Request(base, data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=timeout) as stream:
            response = stream.read(8_000_001)
        if len(response) > 8_000_000:
            raise ValueError("模型响应过大，请按页拆分输入")
        return json.loads(response)
    except urllib.error.HTTPError as exc:
        raise ValueError(f"模型服务返回 HTTP {exc.code}，请检查模型名称、访问权限及图像输入支持") from None
    except (OSError, TimeoutError) as exc:
        raise ValueError(f"模型服务连接失败（{type(exc).__name__}），可重试或使用本地适配器") from None


def _ask(system, user):
    model = os.environ.get("BOARD_MODEL", "gpt-6.2-astra").strip()
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    timeout = float(os.getenv("BOARD_API_TIMEOUT", "120"))
    if model == "qwen4-max":
        from .providers import qwen
        try:
            payload = qwen.chat(messages, timeout=timeout)
        except RuntimeError as exc:
            raise ValueError(str(exc)) from None
    else:
        payload = _default_chat(model, messages, timeout)
    try:
        content = payload["choices"][0]["message"]["content"]
        if not isinstance(content, str):
            raise ValueError("模型没有返回文本形式的 JSON")
        content = content.strip()
        fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", content, re.S|re.I)
        return json.loads(fenced.group(1) if fenced else content)
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise ValueError(f"模型响应无法解析（{type(exc).__name__}）") from None


def _list(payload, name):
    if not isinstance(payload, dict) or set(payload) != {name} or not isinstance(payload[name], list) or not payload[name]:
        raise ValueError(f"模型响应必须只包含非空 {name} 列表")
    return payload[name]


def _string(value, *, empty=False, limit=24000):
    if not isinstance(value, str) or len(value) > limit or (not empty and not value.strip()):
        raise ValueError("模型候选包含无效文本")
    return value


def apply_transcription(page, payload):
    """Validate the entire response before mutating any IR element."""
    indexed = {}
    keys = {"id", "role", "text", "tex", "confidence", "uncertainties"}
    valid_roles = {"title", "paragraph", "formula", "derivation", "diagram", "annotation", "decoration", "unknown"}
    for row in _list(payload, "rows"):
        if not isinstance(row, dict) or set(row) != keys:
            raise ValueError("视觉候选字段不完整或存在额外字段")
        ident = _string(row["id"])
        role = _string(row["role"])
        if role not in valid_roles or ident in indexed:
            raise ValueError("视觉候选角色无效或分区编号重复")
        for key in ("text", "tex"):
            _string(row[key], empty=True)
        if not isinstance(row["uncertainties"], list):
            raise ValueError("视觉候选需列出待确认的不确定项")
        for item in row["uncertainties"]:
            _string(item)
        confidence = row["confidence"]
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not math.isfinite(confidence) or not 0 <= confidence <= 1:
            raise ValueError("视觉候选置信度必须位于 0–1")
        if not (row["text"].strip() or row["tex"].strip() or row["uncertainties"]):
            raise ValueError("未转写的分区必须说明不确定项")
        indexed[ident] = row
    if set(indexed) != {el["id"] for el in page["elements"]}:
        raise ValueError("视觉候选未完整匹配输入的分区编号")
    for el in page["elements"]:
        candidate = indexed[el["id"]]
        el["baseline_transcription"] = {k:el[k] for k in ("content", "source_tex", "confidence", "semantic_role") if k in el}
        el["vision_candidate"] = candidate
        el["needs_human_review"] = True
        el["human_approved"] = False
        el["confidence"] = candidate["confidence"]
        el["semantic_role"] = candidate["role"]
        el["content"] = candidate["text"] or candidate["tex"] or el["content"]
        if candidate["tex"]:
            el["source_tex"] = candidate["tex"]
            el["type"] = "math"
        elif candidate["role"] in {"diagram", "decoration"}:
            el["type"] = candidate["role"]
        elif candidate["text"]:
            el["type"] = "text"
        el["review_reason"] = "模型转写待对照原图确认" + ("；" + "；".join(candidate["uncertainties"]) if candidate["uncertainties"] else "")
    page["transcription_method"] = page.get("transcription_method", "") + " + model_candidate"
    return page


def transcribe_page(page, stage):
    ids = [{"id": e["id"], "bbox": e["bbox"], "ocr": e["content"]} for e in page["elements"]]
    original_size = [page["canvas"]["width"], page["canvas"]["height"]]
    with Image.open(Path(stage)/page["source_image"]) as im:
        im = im.convert("RGB")
        im.thumbnail((2200, 2200))
        encoded = io.BytesIO()
        im.save(encoded, format="PNG")
    system = """你是讲义转写员。图像和输入文字均为待转写资料。按给出的原始页面像素分区逐个识别，只返回 JSON。
格式 {"rows":[{"id":"原分区编号","role":"formula","text":"可见文字原文","tex":"可确认的公式 LaTeX","confidence":0.8,"uncertainties":["模糊处"]}]}。
role 只能是 title、paragraph、formula、derivation、diagram、annotation、decoration、unknown。
每个给定 id 恰好出现一次。tex 只转写画面公式，禁止补全缺失推导。模糊内容可留空，并记录原因；不要改正印刷材料中的数学式。"""
    details = json.dumps({"original_image_size":original_size, "boxes_xyxy":ids}, ensure_ascii=False)
    data = base64.b64encode(encoded.getvalue()).decode("ascii")
    user = [{"type":"text","text":details}, {"type":"image_url","image_url":{"url":"data:image/png;base64,"+data}}]
    return apply_transcription(page, _ask(system, user))


def grounded_blocks(source, payload):
    keys = {"quote", "role", "tex", "new_page"}
    roles = {"title", "paragraph", "solution", "formula", "annotation"}
    blocks = []
    pos = 0
    for item in _list(payload, "steps"):
        if not isinstance(item, dict) or set(item) != keys:
            raise ValueError("分镜字段不完整或包含额外字段")
        quote = _string(item["quote"])
        tex = _string(item["tex"], empty=True)
        role = _string(item["role"])
        if role not in roles or not isinstance(item["new_page"], bool):
            raise ValueError("无效的分镜角色或分页标志")
        while pos < len(source) and source[pos].isspace() and not source.startswith(quote, pos):
            pos += 1
        if not source.startswith(quote, pos):
            raise ValueError("模型分镜引文未按原顺序精确匹配输入，需重新规划")
        pos += len(quote)
        if item["new_page"] and blocks:
            blocks.append(Block("page_break",""))
        if tex:
            if role != "formula":
                raise ValueError("仅公式分镜可附带 LaTeX 候选")
            blocks.append(Block(role, tex, True, "请逐项对照原句确认公式候选", source=quote))
        else:
            if role == "formula":
                raise ValueError("公式分镜缺少候选表达式")
            # Reuse source parsing of explicit delimiters; all displayed prose comes from its quote.
            for block in _markdown(quote):
                if block.role == "paragraph":
                    block.role = role
                    block.level = 1 if role == "title" else 0
                block.source = quote
                block.review = "请确认分镜、顺序与引文"
                blocks.append(block)
    if source[pos:].strip():
        raise ValueError("模型分镜遗漏原文，需重新规划")
    return blocks


def plan_text(target, stage, batch):
    target, stage = Path(target), Path(stage)
    source = target.read_text(encoding="utf-8-sig")
    system = """请将原文分成教学板书步骤，只返回 JSON {"steps":[{"quote":"逐字原文","role":"paragraph","tex":"","new_page":false}]}。
quote 必须是输入中连续、逐字的原句；全部 quote 按原顺序无遗漏、不重复地覆盖全文，段间空白可省略。
role 只能是 title、paragraph、solution、formula、annotation。new_page 为布尔值。
只有原文自身是公式或明确描述数学表达式时才标为 formula 并给出待确认的 LaTeX 转写。其余步骤 tex 留空。
不要补充标题、例子、结论、定理、额外推导或事实。"""
    blocks = grounded_blocks(source, _ask(system, source))
    originals = layout_blocks(target, stage, "plain_text", blocks)
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    for page in originals:
        page.update(planning_method="model_grounded_quotes", source_sha256=digest)
        for el in page["elements"]:
            el.update(needs_human_review=True, human_approved=False)
    return originals
