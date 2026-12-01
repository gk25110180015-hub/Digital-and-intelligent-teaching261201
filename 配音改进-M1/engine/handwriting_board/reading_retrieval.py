"""Exact retrieval for a closed vocabulary of mathematical letter names.

The index accepts English names, Greek glyph variants and TeX commands. Each
decision cites a specific reading record. Only the selected cue instructions
and optional term aliases are included in the official provider request body.
"""

import hashlib
import json
import re
from pathlib import Path


CORPUS = Path(__file__).resolve().parents[1] / "references/math-lexicon"
DEFAULT_PROFILE = {"profile": "math-en", "phi_variant": "en-fai"}
GREEK_SSML_PROFILE = "ipa-v1"
GREEK_GLYPH_SSML_PROFILE = "ipa-glyph-v1"
GREEK_CMU_PHI_PROFILE = "cmu-phi-v1"


def greek_ssml_controls(u, rules):
    """Realize the course IPA chart as scoped tags, independently of prose guidance."""
    from .greek_ipa import iter_greek
    profile = u.get("doubao_greek_ssml")
    if profile not in (GREEK_SSML_PROFILE, GREEK_GLYPH_SSML_PROFILE, GREEK_CMU_PHI_PROFILE):
        raise ValueError("Unknown Doubao Greek SSML profile")
    if "selected_same_voice_repair" in u:
        raise ValueError("Choose either the pinned recording or native Greek SSML for this cue")
    # Both substrates produced AY/IY contrast in the larger acoustic interval.
    # Greek glyphs can receive a nominal 30 ms subtitle despite a longer vowel;
    # Latin names are the default for the teaching video's timed writing.
    glyph_mode = profile == GREEK_GLYPH_SSML_PROFILE
    surface_key = "glyph" if glyph_mode else "name"
    terms = [dict(term, ssml_surface=term[surface_key]) for term in iter_greek(u["spoken_text"])]
    phi_record = None
    if profile == GREEK_CMU_PHI_PROFILE and any(t["name"] == "phi" for t in terms):
        phi_record = next(r for r in GreekReadingIndex().search("phi")
                          if r["variant"] == "en-fai" and r["language"] == "en")
    spans = {(term["start"], term["end"]) for term in terms}
    combined = [r for r in rules if (r["start"], r["end"]) not in spans]
    for term in terms:
        kind, value = "ipa", term["ipa"]
        if phi_record is not None and term["name"] == "phi":
            if phi_record["phonemes"] != value:
                raise ValueError("Retrieved CMU and chart IPA targets disagree for phi")
            kind, value = "cmu", phi_record["cmu"]
        combined.append(dict(start=term["start"], end=term["end"], text=term["text"], kind=kind,
                             value=value, glyph=term["glyph"], letter=term["name"],
                             canonical_glyph=term["canonical_glyph"], ssml_surface=term["ssml_surface"]))
    method = "greek_ipa_tag_with_experimental_glyph" if glyph_mode else "greek_ipa_tag_with_latin_name"
    trace = dict(profile=profile, method=method, query_spans=terms,
                 acoustic_verification="not_established_by_request_or_word_alignment")
    if glyph_mode:
        trace["timing_note"] = "A nominal 30 ms glyph subtitle is not an independent phonetic boundary."
    if profile == GREEK_CMU_PHI_PROFILE:
        trace["method"] = "greek_ipa_with_retrieved_cmu_phi"
        if phi_record is not None:
            trace["phi_reading_record"] = phi_record
    trace["selected_evidence_sha256"] = _digest(trace)
    return sorted(combined, key=lambda r: r["start"]), trace


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


class GreekReadingIndex:
    def __init__(self, directory=CORPUS):
        course = json.loads((directory / "greek-letters.json").read_text(encoding="utf-8"))
        evidence = json.loads((directory / "greek-reading-evidence.json").read_text(encoding="utf-8"))
        self.version = evidence["version"]
        self.checked_on = evidence["checked_on"]
        self.hash = _digest([course, evidence])
        self.sources = evidence["sources"].copy()
        self.sources["course"] = {
            "title": "课程希腊字母发音档案", "path": "references/math-lexicon/greek-letters.json",
            "version": course["version"], "scope": "当前课程的英语字母名选择",
        }
        self.by_form = {}
        self.by_letter = {}
        for letter in course["letters"]:
            name = letter["name"]
            for form in [name, letter["lower"], letter["upper"], *letter["variants"], *letter["tex_commands"]]:
                self.by_form[form.casefold()] = name
            target = letter["pronunciation"]
            self.by_letter[name] = [{
                "id": f"{name}/course", "letter": name, "variant": "course", "language": "en",
                "alphabet": target["alphabet"], "phonemes": target["phonemes"], "source_ids": ["course"],
                "selection_basis": "既有课程发音档案",
                "guide": f"数学字母 {name} 按英语字母名称连读，课程音标为 {target['alphabet']} {target['phonemes']}。",
            }]
            if name in evidence["letter_notes"]:
                note = evidence["letter_notes"][name]
                self.by_letter[name][0]["classroom_evidence"] = dict(
                    letter_row=name, primary_source_id=note["source"], summary=note["cue"],
                    compatible_feature=note["compatible"], alternatives=note.get("alternatives"))
                self.by_letter[name][0]["source_ids"].extend([note["source"], *note.get("also", [])])
                # The full phoneme string always belongs to the course. Only
                # individual features consistent with it enter the voice guide.
                if note["compatible"]:
                    self.by_letter[name][0]["guide"] += note["cue"]
        for record in evidence["records"]:
            if any(s not in self.sources for s in record["source_ids"]):
                raise ValueError("Unknown source for " + record["id"])
            self.by_letter[record["letter"]].append(record)
        # Avoid partial matches such as 'eta' inside 'beta' or 'phi' in 'phishing'.
        names = sorted((k for k in self.by_form if k.isascii()), key=len, reverse=True)
        glyphs = "".join(k for k in self.by_form if not k.isascii())
        self.token = re.compile(r"(?<![A-Za-z\\])(?:" + "|".join(map(re.escape, names)) +
                                r")(?![A-Za-z])|[" + re.escape(glyphs) + "]", re.I)

    def search(self, form):
        """Return competing records and their source descriptors for one exact form."""
        name = self.by_form.get(form.casefold())
        return [dict(record, sources=[dict(id=k, **self.sources[k]) for k in record["source_ids"]])
                for record in self.by_letter.get(name, [])]

    def augment(self, u, rules):
        config = u["reading_rag"]
        if config.get("profile") != "math-en" or config.get("phi_variant", "en-fai") not in {"en-fai", "en-fii"}:
            raise ValueError("Select a documented English classroom variant with profile math-en")
        if set(config) - {"profile", "phi_variant", "phi_alias"}:
            raise ValueError("Unknown reading_rag option")
        matches = []
        explicit = {(s["start"], s["end"]) for s in u.get("pronunciation_spans", [])}
        for match in self.token.finditer(u["spoken_text"]):
            form = match.group()
            # Sum and product can use capital Greek glyphs as operators. The
            # mathematical reading plan must explicitly mark the letter sense.
            if form in {"Σ", "Π"} and match.span() not in explicit:
                continue
            name = self.by_form.get(form.casefold())
            if name:
                matches.append(dict(start=match.start(), end=match.end(), text=form, letter=name))
        if not matches:
            return rules, [], None

        hits, decisions, instructions = [], [], []
        names = dict.fromkeys(m["letter"] for m in matches)
        spans = {(m["start"], m["end"]) for m in matches}
        other = [r for r in rules if (r["start"], r["end"]) not in spans]
        if any(r["start"] < m["end"] and m["start"] < r["end"] for r in other for m in matches):
            raise ValueError("A retrieved letter overlaps a different pronunciation control")
        for name in names:
            candidates = self.search(name)
            hits.extend(candidates)
            want = config.get("phi_variant", "en-fai") if name == "phi" else "course"
            selected = next(r for r in candidates if r["variant"] == want and r["language"] == "en")
            guide = selected["guide"]
            # The lexical entry defines the target. An experimental TTS spelling
            # is a realization strategy, never a source or a listening result.
            alias = config.get("phi_alias") if name == "phi" else None
            if alias is not None and (not isinstance(alias, str) or not alias.strip() or len(alias) > 48):
                raise ValueError("Invalid experimental phi alias")
            if not alias and name == "phi" and want == "en-fii":
                alias = "fee"
            for hit in matches:
                if hit["letter"] != name:
                    continue
                target = alias or name
                if target != hit["text"]:
                    other.append(dict(start=hit["start"], end=hit["end"], text=hit["text"], kind="alias", value=target))
            instructions.append(guide)
            decisions.append(dict(letter=name, variant=want, record_id=selected["id"], alphabet=selected["alphabet"],
                                  phonemes=selected["phonemes"], cmu=selected.get("cmu"), guide=guide, alias=alias,
                                  source_ids=selected["source_ids"], selection_basis=selected["selection_basis"],
                                  acoustic_verification="pending"))
        trace = dict(version=self.version, checked_on=self.checked_on, method="exact_letter_index",
                     profile=config["profile"], corpus_sha256=self.hash, query_spans=matches, hits=hits,
                     decisions=decisions, selected_evidence_sha256=_digest([matches, hits, decisions]))
        return sorted(other, key=lambda r: r["start"]), instructions, trace


def enable_reading_retrieval(utterances):
    """Mark new math plans at authoring time without migrating archived assets."""
    from .greek_ipa import iter_greek
    index = GreekReadingIndex()
    for row in utterances:
        if "selected_same_voice_repair" in row:
            continue
        candidate = dict(row, reading_rag=row.get("reading_rag", DEFAULT_PROFILE))
        if index.augment(candidate, [])[2]:
            row["reading_rag"] = dict(candidate["reading_rag"])
        if "doubao_greek_ssml" not in row:
            names = {term["name"] for term in iter_greek(row["spoken_text"])}
            if names:
                row["doubao_greek_ssml"] = GREEK_CMU_PHI_PROFILE if "phi" in names else GREEK_SSML_PROFILE
