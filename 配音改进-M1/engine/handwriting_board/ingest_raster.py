"""Exact-pixel source pages with reviewed sample manifests and generic OCR review."""
import csv
import hashlib
import io
import json
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps


def _element(index, role, box, content, kind="text", confidence=1., review=False):
    return {
        "id": f"e{index:03}", "type": kind, "content": content,
        "source_text": content, "bbox": box, "source_region": box.copy(),
        "reading_order": index, "semantic_role": role, "style": {},
        "animation_level": "page_reveal", "stroke_source": "source_pixels",
        "confidence": confidence, "human_approved": False, "needs_human_review": review,
        "pause_after": .45,
    }


def _normalize(image, path, asset_dir):
    # Preserve the original input file; derived coordinates refer to the displayed orientation.
    native = ImageOps.exif_transpose(image)
    has_alpha = "A" in native.getbands() or "transparency" in native.info
    if has_alpha:
        rgba = native.convert("RGBA")
        base = Image.new("RGB", rgba.size, "white")
        base.paste(rgba, mask=rgba.getchannel("A"))
    else:
        base = native.convert("RGB")
    if has_alpha or image.getexif().get(274, 1) != 1 or image.format not in ("PNG", "JPEG"):
        asset_dir.mkdir(parents=True, exist_ok=True)
        path = asset_dir / "normalized.png"
        base.save(path)
    return base, path


def _bands(mask, gap):
    ys = np.flatnonzero(mask)
    if not len(ys):
        return []
    groups = np.split(ys, np.flatnonzero(np.diff(ys) > gap + 1) + 1)
    return [(int(y[0]), int(y[-1]) + 1) for y in groups]


def _segments(image):
    width, height = image.size
    scale = min(1., 1280 / max(image.size))
    thumb = image.resize((max(1, round(width * scale)), max(1, round(height * scale))))
    rgb = np.asarray(thumb, dtype=np.int16)
    th, tw = rgb.shape[:2]
    step = max(1, tw // 250)
    baseline = np.median(rgb[:, ::step], axis=1).astype(np.int16)
    ink = np.abs(rgb - baseline[:, None, :]).max(axis=2) > 38
    # Thin solid frame lines should stay part of the empty board.
    ink[:, ink.mean(axis=0) > .96] = False
    boxes = []
    for top, bottom in _bands(ink.sum(axis=1) >= max(2, tw * .001), max(1, th // 180)):
        xs = np.flatnonzero(ink[top:bottom].any(axis=0))
        if len(xs):
            boxes.append([max(0, int((xs[0] - 2) * width / tw)),
                          max(0, int((top - 1) * height / th)),
                          min(width, int(np.ceil((xs[-1] + 3) * width / tw))),
                          min(height, int(np.ceil((bottom + 1) * height / th)))])
    # When the page has no extractable foreground its full raster is still preserved for review.
    return boxes or [[0, 0, width, height]]


def _ocr(path):
    executable = shutil.which("tesseract")
    if not executable:
        return [], "未安装 tesseract，保留原图分区供校对"
    try:
        available = subprocess.check_output([executable, "--list-langs"], text=True, timeout=15).splitlines()
        langs = "+".join(x for x in ("chi_sim", "eng") if x in available)
        args = [executable, str(path), "stdout", "--psm", "3"] + (["-l", langs] if langs else []) + ["tsv"]
        output = subprocess.run(args, check=True, capture_output=True, text=True, timeout=180).stdout
        words = []
        for row in csv.DictReader(io.StringIO(output), delimiter="\t", quoting=csv.QUOTE_NONE):
            value = (row["text"] or "").strip()
            if value and row["level"] == "5":
                left, top, width, height = (int(row[key]) for key in ("left", "top", "width", "height"))
                words.append((left + width / 2, top + height / 2, value, float(row["conf"]) / 100))
        return words, f"Tesseract ({langs or 'default'})"
    except (subprocess.SubprocessError, ValueError, KeyError, OSError) as error:
        return [], f"OCR 未完成，保留原图供校对 ({type(error).__name__})"


def _pdf_words(xml_page, width, height):
    sx, sy = width / float(xml_page.get("width")), height / float(xml_page.get("height"))
    words = []
    for word in xml_page.iter():
        if word.tag.split("}")[-1] == "word":
            x = (float(word.get("xMin")) + float(word.get("xMax"))) / 2 * sx
            y = (float(word.get("yMin")) + float(word.get("yMax"))) / 2 * sy
            words.append((x, y, "".join(word.itertext()), .88))
    return words


def image_page(source, root, *, pdf_meta=None):
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    source_file = source.relative_to(root).as_posix()
    catalog = json.loads(Path(__file__).with_name("sample_integrals.json").read_text(encoding="utf8"))
    with Image.open(source) as original:
        image, normalized = _normalize(original, source, root / "assets" / digest)
    w, h = image.size
    page = {"source_type": "image", "source_file": source_file, "page_id": "p_" + digest[:12],
            "canvas": {"width": w, "height": h, "background": "#ffffff"},
            "source_image": normalized.relative_to(root).as_posix(), "elements": []}
    if digest in catalog and pdf_meta is None:
        entry = catalog[digest]
        page["sample_index"] = entry["sample_index"]
        page["transcription_method"] = "source_sha256_and_visually_checked_manifest"
        for index, block in enumerate(entry["blocks"], 1):
            role, content = block["role"], block["content"]
            math = role in {"formula", "derivation"}
            el = _element(index, role, block["bbox"], content, "math" if math else "text")
            if math:
                el["source_tex"] = content
            page["elements"].append(el)
    else:
        native = _pdf_words(pdf_meta, w, h) if pdf_meta is not None else []
        words, method = (native, "PDF 内嵌文字") if native else _ocr(normalized)
        page["transcription_method"] = method
        for index, box in enumerate(_segments(image), 1):
            x0, y0, x1, y1 = box
            contained = [word for word in words if x0 <= word[0] < x1 and y0 <= word[1] < y1]
            content = " ".join(word[2] for word in contained)
            confidence = max(0., min((word[3] for word in contained), default=0.))
            # Do not promote unreviewed OCR hypotheses to LaTeX.
            maybe_math = re.search(r"[=∫√≤≥∑∂]|[a-zA-Z]\s*[+^]\s*\w", content)
            role = "formula_candidate" if maybe_math else ("paragraph" if content else "untranscribed_region")
            el = _element(index, role, box, content, "text" if content else "image", confidence, True)
            el["review_reason"] = "请对照原图核对分区、阅读顺序、公式结构和 OCR 文本"
            page["elements"].append(el)
        if native:
            page["pdf_text"] = " ".join(word[2] for word in native)
    return page


def pdf_pages(source, root):
    for name in ("pdftoppm", "pdfinfo"):
        if not shutil.which(name):
            raise RuntimeError(f"读取 PDF 需要 Poppler 的 {name}")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    asset_dir = root / "assets" / digest
    asset_dir.mkdir(parents=True, exist_ok=True)
    info = subprocess.check_output(["pdfinfo", str(source)], text=True)
    match = re.search(r"^Pages:\s+(\d+)", info, flags=re.M)
    if not match:
        raise ValueError(f"无法确定 PDF 页数 {source.name}")
    pages = []
    for index in range(1, int(match.group(1)) + 1):
        prefix = asset_dir / f"page-{index:04}"
        page_args = ["-f", str(index), "-l", str(index)]
        # Gather native words first; use OCR for scanned pages.
        native = None
        native_warning = None
        if shutil.which("pdftotext"):
            extracted = subprocess.run(["pdftotext", *page_args, "-bbox-layout", str(source), "-"],
                                       capture_output=True)
            try:
                if extracted.returncode == 0:
                    native = next((n for n in ET.fromstring(extracted.stdout).iter()
                                   if n.tag.split("}")[-1] == "page"), None)
            except ET.ParseError:
                native_warning = "PDF 内嵌文本无法解析，已改用页面 OCR"
        subprocess.run(["pdftoppm", *page_args, "-r", "144", "-singlefile", "-png",
                        str(source), str(prefix)], check=True, capture_output=True)
        page = image_page(prefix.with_suffix(".png"), root, pdf_meta=native)
        page.update(source_type="pdf", source_file=source.relative_to(root).as_posix(),
                    source_page=index, page_id=f"p_{digest[:12]}_{index}")
        if native_warning:
            page["ingest_warning"] = native_warning
        pages.append(page)
    return pages
