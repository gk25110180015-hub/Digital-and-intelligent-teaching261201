"""Select course English letter names while keeping source spans and Greek glyphs."""
import json
import re
import unicodedata
from pathlib import Path

from .vector_parser import SYMBOLS


TABLE = Path(__file__).resolve().parents[1] / "references/math-lexicon/greek-ipa.json"
_table = json.loads(TABLE.read_text(encoding="utf-8"))
_by_name = {record["name"]: record for record in _table["letters"]}
_by_lower = {record["glyph"]: record for record in _table["letters"]}
_variants = {"ϐ":"β", "ϵ":"ε", "ϑ":"θ", "ϴ":"θ", "ϰ":"κ", "ϖ":"π",
             "ϱ":"ρ", "ς":"σ", "ϒ":"υ", "ϕ":"φ"}
_glyphs = {**{glyph: glyph for glyph in _by_lower},
           **{glyph.upper(): glyph for glyph in _by_lower}, **_variants}

# Consume a whole English word or TeX command, including unknown ones, so a
# partial match cannot turn "alphabetical" or "\sum" into a letter reading.
_tokens = re.compile(r"\\[A-Za-z]+|[A-Za-z]+|[" + re.escape("".join(_glyphs)) +
                     r"\U0001D6A8-\U0001D7CB]")


def resolve_greek(form):
    """Look up one complete letter form. Latin lookalikes and ∑/∏ are operators or other symbols."""
    if form.startswith("\\"):
        glyph = SYMBOLS.get(form[1:])
    elif form.isascii():
        record = _by_name.get(form.lower())
        glyph = record["glyph"] if record else None
    elif len(form) == 1 and unicodedata.name(form, "").startswith("MATHEMATICAL "):
        glyph = unicodedata.normalize("NFKC", form)
    else:
        glyph = form
    record = _by_lower.get(_glyphs.get(glyph))
    if record is None:
        return None
    # Preserve the submitted math-style character itself when it is already a
    # Greek glyph. For a TeX command, use the same glyph as the board renderer.
    tag_glyph = form if not form.isascii() else glyph
    return {**record, "glyph": tag_glyph, "canonical_glyph": record["glyph"],
            "language": "en", "source": _table["sources"][record["source_id"]]}


def iter_greek(text):
    """Yield each source occurrence once, in reading order, with half-open code-point offsets."""
    for match in _tokens.finditer(text):
        record = resolve_greek(match.group())
        if record:
            yield {**record, "text": match.group(), "start": match.start(), "end": match.end()}
