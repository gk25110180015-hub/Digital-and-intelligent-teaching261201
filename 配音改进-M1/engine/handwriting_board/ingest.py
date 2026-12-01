"""Dispatch all source families into editable page IR, preserving provenance."""
from hashlib import sha256
from pathlib import Path
import shutil

from .ingest_raster import image_page, pdf_pages
from .ingest_sources import source_pages


IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp"}
SOURCE_SUFFIXES = {".md", ".markdown", ".tex", ".latex", ".txt"}


def adapt(path, workdir):
    """Ingest one source. All generated and referenced assets live under workdir."""
    root = Path(workdir).resolve()
    source = Path(path).resolve()
    if not source.is_file():
        raise ValueError(f"找不到输入文件 {source}")
    try:
        source.relative_to(root)
    except ValueError:
        folder = root / "input" / sha256(source.read_bytes()).hexdigest()[:16]
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / source.name
        from .ingest_figures import copy_figures
        shutil.copy2(source, target)
        copy_figures(source, target)
        source = target
    suffix = source.suffix.lower()
    if suffix in IMAGE_SUFFIXES:
        return [image_page(source, root)]
    if suffix == ".pdf":
        return pdf_pages(source, root)
    if suffix in SOURCE_SUFFIXES:
        return source_pages(source, root)
    raise ValueError(f"不支持的输入类型 {source.suffix}")
