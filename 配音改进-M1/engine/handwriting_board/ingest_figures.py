"""Resolve explicitly referenced local raster figures in a lecture's own folder."""
from dataclasses import replace
from pathlib import Path
import re
import shutil
from urllib.parse import unquote, urlsplit

from PIL import Image, ImageOps

RASTER = (".png",".jpg",".jpeg",".webp",".tif",".tiff",".bmp")
MARKDOWN = re.compile(r"""`[^`\n]*`|!\[([^\]\n]*)\]\(\s*(?:<([^>\n]+)>|([^\s()]+))(?:\s+(?:"[^"]*"|'[^']*'))?\s*\)""")
LATEX = re.compile(r"\\includegraphics\*?\s*(?:\[[^\]]*\]\s*)?\{([^{}]+)\}")


def local_figure(folder, reference):
    try:
        url = urlsplit(reference)
    except ValueError:
        return None
    if url.scheme or url.netloc or url.query or url.fragment:
        return None
    rel = Path(unquote(url.path))
    if not rel.parts or rel.is_absolute() or ".." in rel.parts or "\\" in str(rel):
        return None
    candidates = [rel] if rel.suffix else [rel.with_suffix(ext) for ext in RASTER]
    folder = folder.resolve()
    found = [p for p in candidates if p.suffix.lower() in RASTER and
             (folder/p).resolve().is_relative_to(folder) and (folder/p).is_file()]
    return found[0] if len(found)==1 else None


def figure_blocks(blocks, kind):
    pattern = LATEX if kind=="latex" else MARKDOWN
    for block in blocks:
        if block.math or block.role not in ("paragraph","figure","quote","list_item","title","subheading"):
            yield block
            continue
        pos = 0
        for m in pattern.finditer(block.body):
            if m.group()[0]=="`":
                continue
            if pos<m.start() and block.body[pos:m.start()].strip():
                yield replace(block,body=block.body[pos:m.start()])
            caption = "" if kind=="latex" else m[1]
            reference = m[1] if kind=="latex" else m[2] or m[3]
            yield replace(block, role="image_reference", body=caption or reference,
                          source=m.group(), figure_reference=reference)
            pos = m.end()
        if pos==0 or block.body[pos:].strip():
            yield replace(block,body=block.body[pos:])


def dependencies(source):
    ext = source.suffix.lower()
    if ext not in (".md",".markdown",".tex",".latex"):
        return set()
    from .ingest_sources import _markdown, _tex
    data = source.read_text(encoding="utf-8-sig")
    kind = "latex" if ext in (".tex",".latex") else "markdown"
    blocks = _tex(data) if kind=="latex" else _markdown(data)
    paths = set()
    for block in figure_blocks(blocks,kind):
        if block.figure_reference:
            relative = local_figure(source.parent, block.figure_reference)
            if relative is not None:
                paths.add(relative)
    return paths


def copy_figures(source, target):
    for relative in dependencies(source):
        dest = target.parent/relative
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(source.parent/relative,dest)


def image_element(block, path, root, y, index, block_index):
    relative = local_figure(path.parent,block.figure_reference)
    if relative is None:
        return None
    asset = path.parent/relative
    try:
        with Image.open(asset) as im:
            viewed = ImageOps.exif_transpose(im)
            width,height = viewed.size
    except (OSError,ValueError):
        return None
    factor = min(1270/width, 520/height)
    w,h = max(1,round(width*factor)),max(1,round(height*factor))
    x = (1920-w)//2
    return {"id":f"e{index:03}","type":"image","content":block.body,
            "source_text":block.source,"asset_path":asset.relative_to(root).as_posix(),
            "source_region":None,"source_block":block_index,"semantic_role":"figure",
            "bbox":[x,y,x+w,y+h],"reading_order":index,"animation_level":"page_reveal",
            "stroke_source":"referenced_source_image","confidence":1.,
            "needs_human_review":False,"human_approved":False,"pause_after":.5,"style":{}}
