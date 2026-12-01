"""Compile and cache one complete classroom utterance, before any legacy splice routing."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import wave

from .narration_audio import SR, content_hash, digest, measure, normalized, write_wave
from .storage import read, save
from .providers import doubao, qwen
from .reading_retrieval import GreekReadingIndex, greek_ssml_controls

PROVIDERS = {"doubao": doubao, "qwen": qwen}
GREEK = {"faɪ": ("fye", "F AY1"), "saɪ": ("sigh", "S AY1")}
STYLE = "用普通话向大学生讲解数学，语气自然，读准变量和术语。"
PHI_GUIDE = "讲到数学字母 phi 时只读一个音节，先发清辅音 f，再滑向英文 eye 的双元音，与 sigh 押韵。"


def reading_hash(u, provider=None, evidence=None):
    identity = {k: u.get(k) for k in ("spoken_text", "pronunciation_spans",
                "native_controls", "pronunciation_strategy", "retry_context")}
    if provider == "doubao" and "doubao_greek_ssml" in u:
        if evidence is None:
            _, evidence = greek_ssml_controls(u, [])
        identity["greek_ssml"] = evidence["selected_evidence_sha256"]
    elif provider == "doubao" and "reading_rag" in u:
        if evidence is None:
            _, _, evidence = GreekReadingIndex().augment(u, [])
        if evidence:
            identity["retrieved_reading"] = evidence["selected_evidence_sha256"]
    return content_hash(identity)


def check_published_reading(u, entry, provider):
    if entry.get("reading_hash") != reading_hash(u, provider):
        raise ValueError(f"Stale native reading for {u['id']}; run synthesize")
    published = entry.get("selected_repair_record_sha256")
    selected = u.get("selected_same_voice_repair") if provider == "doubao" else None
    if selected is None:
        if published is None:
            return
    elif re.fullmatch(r"[0-9a-f]{64}", str(selected.get("record_sha256"))) and published == selected["record_sha256"]:
        return
    raise ValueError(f"Published audio does not match the selected repair for {u['id']}; run synthesize")


def align_returned_text(text, rules, returned):
    """Map each normalized provider character to a half-open span of the script.

    An alias has no internal character correspondence. All its characters map
    to the full source span, so an event boundary inside it cannot split it.
    """
    parts = []
    cursor = 0
    for rule in sorted(rules, key=lambda r: r["start"]):
        start, end = rule["start"], rule["end"]
        if start > cursor:
            parts.append((cursor, start, None))
        parts.append((start, end, rule))
        cursor = end
    if cursor < len(text):
        parts.append((cursor, len(text), None))

    # A service may echo one alias and expand another. Track only reachable
    # offsets, recording one predecessor at each to reconstruct the match.
    target = normalized(returned)
    steps = []
    offsets = {0}
    for start, end, rule in parts:
        options = [normalized(text[start:end])]
        if rule and rule["kind"] == "alias":
            options.append(normalized(rule["value"]))
        if rule and "glyph" in rule:
            options.extend(normalized(rule[key]) for key in ("glyph", "canonical_glyph", "letter", "value"))
        next_offsets = {}
        for pos in offsets:
            for option in options:
                if target.startswith(option, pos):
                    next_offsets.setdefault(pos + len(option), pos)
        if not next_offsets:
            return None
        steps.append(next_offsets)
        offsets = next_offsets.keys()
    if len(target) not in offsets:
        return None
    bounds = [len(target)]
    for step in reversed(steps):
        bounds.append(step[bounds[-1]])
    bounds.reverse()
    positions = []
    spans = {}
    for (start, end, rule), left, right in zip(parts, bounds, bounds[1:]):
        if rule is not None:
            spans[(start, end)] = [left, right]
        source = text[start:end]
        chars = [normalized(c) for c in source]
        if ((rule and (rule["kind"] == "alias" or "glyph" in rule)) or "".join(chars) != target[left:right]):
            positions.extend([(start, end)] * (right - left))
        else:
            for i, char in enumerate(chars, start):
                positions.extend([(i, i + 1)] * len(char))
    return positions, spans


def provider_text_check(text, rules, metadata):
    returned = metadata.get("provider_normalized_text")
    if returned is None and metadata.get("alignment_events"):
        returned = "".join(e["text"] for e in metadata["alignment_events"])
    if returned is None:
        return {"status": "not_returned", "text": None}
    return {"status": "matched" if align_returned_text(text, rules, returned) is not None else "needs_review",
            "text": returned}


def mapped_events(text, rules, metadata, duration):
    words = metadata.get("alignment_events") or []
    if not words:
        return [], "unavailable"
    returned = "".join(w["text"] for w in words)
    layout = align_returned_text(text, rules, returned)
    if layout is None:
        return [], "unmapped_provider_events"
    positions, _ = layout
    normalized_returned = normalized(returned)
    events = []
    cursor = 0
    previous_time = 0.
    for i, w in enumerate(words):
        letters = normalized(w["text"])
        if not letters:
            continue
        if not normalized_returned.startswith(letters, cursor):
            return [], "unmapped_provider_events"
        end = cursor + len(letters)
        start_s, end_s = w["start_ms"] / 1000, w["end_ms"] / 1000
        if not (previous_time <= start_s < end_s <= duration + 1/SR):
            return [], "unmapped_provider_events"
        previous_time = start_s
        lo, hi = positions[cursor][0], positions[end - 1][1]
        if events and lo < events[-1]["spoken_span"][1]:
            # The service split one alias between events. Join whole events,
            # including any adjacent syllables that lack a separate boundary.
            event = events[-1]
            hi = max(hi, event["spoken_span"][1])
            event["text"] = text[event["spoken_span"][0]:hi]
            event["spoken_span"][1] = hi
            event["provider_event_span"][1] = i + 1
            event["provider_normalized_span"][1] = end
            event["end_s"] = max(event["end_s"], end_s)
        else:
            events.append(dict(text=text[lo:hi], spoken_span=[lo, hi],
                               provider_event_span=[i, i+1], provider_normalized_span=[cursor, end],
                               start_s=start_s, end_s=end_s))
        cursor = end
    if cursor != len(positions) or normalized("".join(e["text"] for e in events)) != normalized(text):
        return [], "unmapped_provider_events"
    return events, "provider_events"


def rule_positions(text, rules, body, returned_text, provider_words=()):
    """Character positions in the submitted payload and observed normalized transcript."""
    aligned = align_returned_text(text, rules, returned_text) if returned_text is not None else None
    observed = aligned[1] if aligned is not None else {}
    request_field = "ssml" if "ssml" in body else "input.text" if "input" in body else None
    markup = body.get("ssml", body.get("input", {}).get("text", ""))
    tags = re.finditer(r"<(?:phoneme|sub)\b[^>]*>[^<]*</(?:phoneme|sub)>",
                       markup) if request_field else None
    tones = body.get("pronunciation_dictionary", {}).get("tone", [])
    # Segment text can echo the glyph while the timed words return an English
    # name. Compute both axes independently; never borrow character offsets.
    word_bounds = []
    actual = {}
    if request_field == "ssml" and provider_words:
        word_text = "".join(w["text"] for w in provider_words)
        word_layout = align_returned_text(text, rules, word_text)
        if word_layout is not None:
            actual = word_layout[1]
            cursor = 0
            for index, w in enumerate(provider_words):
                stop = cursor + len(normalized(w["text"]))
                word_bounds.append((cursor, stop, index, w))
                cursor = stop
    rows = []
    for rule in sorted(rules, key=lambda r: r["start"]):
        span = (rule["start"], rule["end"])
        row = dict(spoken_span=list(span), kind=rule["kind"], value=rule["value"],
                   returned_normalized_span=observed.get(span))
        if request_field:
            tag = next(tags)
            row.update(request_field=request_field, request_span=list(tag.span()))
            if request_field == "ssml":
                row["submitted_markup"] = tag.group()
                if span in actual:
                    left, right = actual[span]
                    row["timed_word_normalized_span"] = [left, right]
                    row["returned_words"] = [dict(index=i, **w) for lo, hi, i, w in word_bounds
                                             if lo < right and left < hi and lo < hi]
                    words = row["returned_words"]
                    if rule.get("glyph") and rule.get("ssml_surface") == rule["glyph"] and words:
                        duration_ms = words[-1]["end_ms"] - words[0]["start_ms"]
                        if 0 <= duration_ms <= 31:
                            row["word_timing_status"] = "nominal_glyph_window_unfit_for_anchor"
        else:
            row.update(request_field="text", request_span=list(span),
                       dictionary_index=next(i for i, tone in enumerate(tones)
                                             if tone.partition("/")[0] == rule["text"]))
        rows.append(row)
    return rows


def compile_request(u, name, voice, rate):
    text = u["spoken_text"]
    if not re.fullmatch(r"[+-]?\d+%", rate):
        raise ValueError("Expected percentage speech rate")
    speed = 1 + int(rate[:-1]) / 100
    rules = []
    for s in u.get("pronunciation_spans", []):
        if not (s.get("explicit_pronunciation") or s.get("native_required")):
            continue
        kind, value = s["alphabet"], s["phonemes"]
        if kind == "ipa" and value in GREEK:
            alias, phones = GREEK[value]
            kind, value = ("alias", alias) if name == "doubao" else ("cmu", phones)
        elif kind == "arpabet" and name == "qwen":
            kind = "cmu"
        rules.append(dict(start=s["start"], end=s["end"], text=s["text"], kind=kind, value=value))
    # An authored correction replaces only its own span. Other required rules survive.
    for override in u.get("native_controls", []):
        rules = [r for r in rules if (r["start"], r["end"]) != (override["start"], override["end"])]
        rules.append(override)
    strategy = u.get("pronunciation_strategy", "native_sentence")
    style = STYLE
    if strategy == "contextual_sentence_retry" and u.get("retry_context", "").strip():
        style += "以下是只供理解语境的前后文，无需朗读：" + u["retry_context"]
    elif strategy != "native_sentence":
        raise ValueError("A contextual sentence retry requires explicit context")
    if name == "doubao":
        voice = voice or doubao.VOICE
        instructions = [style]
        evidence = None
        ssml_trace = None
        if "doubao_greek_ssml" in u:
            rules, ssml_trace = greek_ssml_controls(u, rules)
            if "phi_reading_record" in ssml_trace:
                instructions.append(ssml_trace["phi_reading_record"]["guide"])
        elif "reading_rag" in u:
            rules, guides, evidence = GreekReadingIndex().augment(u, rules)
            instructions.extend(guides)
        elif any(r["kind"] == "alias" and r["text"].casefold() == "phi"
               and r["value"] in {"fye", "ファイ"} for r in rules):
            instructions.append(PHI_GUIDE)
        req = doubao.build_request(text, rules=rules, instructions=instructions, speed=speed, voice=voice,
                                   ssml=ssml_trace is not None)
        if ssml_trace is not None:
            req["greek_ssml_evidence"] = ssml_trace
        if evidence:
            req["reading_evidence"] = evidence
    else:
        voice = voice or qwen.DEFAULT_VOICE
        req = {"url": qwen.endpoint(), "body": qwen.build_request(
            text, rules, voice=voice, rate=speed, instruction=style)}
    return req, voice, rules


def _project_file(root, relative):
    path = Path(relative)
    target = (root/path).resolve()
    if path.is_absolute() or not target.is_relative_to(root.resolve()):
        raise ValueError("Selected recording refers outside the project")
    return target


def _selected_repair(root, u, voice, rate, evidence):
    """Replay the pinned same-voice edit or stop before any provider request."""
    selection = u["selected_same_voice_repair"]
    path = _project_file(root, selection["record_path"])
    raw_record = path.read_bytes()
    if digest(raw_record) != selection["record_sha256"]:
        raise ValueError(f"Selected repair record hash mismatch for {u['id']}")
    entry = json.loads(raw_record)
    target = next((d for d in (evidence or {}).get("decisions", []) if d["letter"] == "phi"), None)
    proof = entry["repair_provenance"]
    if (target is None or proof["target_ipa"] != target["phonemes"] or proof["donor_voice"] != voice or
            not re.fullmatch(r"[0-9a-f]{64}", proof["donor_pcm_sha256"]) or
            entry["reading_evidence"]["selected_evidence_sha256"] != evidence["selected_evidence_sha256"]):
        raise ValueError(f"Selected repair does not match the retrieved target or donor voice for {u['id']}")
    expected = dict(provider="doubao", model=doubao.MODEL, voice=voice, rate=rate, utterance_id=u["id"],
                    spoken_text=u["spoken_text"], tts_text=u["tts_text"], reading_hash=reading_hash(u, "doubao", evidence))
    if any(entry.get(k) != v for k,v in expected.items()):
        raise ValueError(f"Selected repair for {u['id']} belongs to a different reading, model, voice or rate")
    if content_hash(entry["events"]) != entry["events_sha256"]:
        raise ValueError(f"Selected repair event hash mismatch for {u['id']}")
    metrics = measure(_project_file(root, entry["audio_path"]), entry["events"], u["spoken_text"])
    if any(metrics[k] != entry[k] for k in ("audio_sha256", "pcm_sha256", "sample_rate", "sample_count")):
        raise ValueError(f"Selected repair PCM/WAV hash or size mismatch for {u['id']}")
    if "raw_audio_path" in entry and digest(_project_file(root, entry["raw_audio_path"]).read_bytes()) != entry["raw_sha256"]:
        raise ValueError(f"Selected repair original audio hash mismatch for {u['id']}")
    return dict(entry, cache_hit=True, selected_repair_record_sha256=selection["record_sha256"])


def request_identity(req, name):
    """Bind provider URL, submitted JSON and the selected linguistic evidence to cached PCM."""
    identity = dict(version=1, provider=name, model=PROVIDERS[name].MODEL,
                    request={k:v for k,v in req.items() if k not in {"reading_evidence", "greek_ssml_evidence"}})
    if "reading_evidence" in req:
        identity["selected_evidence_sha256"] = req["reading_evidence"]["selected_evidence_sha256"]
    if "greek_ssml_evidence" in req:
        identity["greek_ssml_evidence_sha256"] = req["greek_ssml_evidence"]["selected_evidence_sha256"]
    return identity


def cached_sentence(root, cache, u, name, voice, rate, profile):
    req, voice, rules = compile_request(u, name, voice, rate)
    if name == "doubao" and "selected_same_voice_repair" in u:
        return _selected_repair(root, u, voice, rate, req.get("reading_evidence"))
    identity = request_identity(req, name)
    key = content_hash(identity)
    cache = cache / "native"
    cache.mkdir(exist_ok=True)
    meta = cache / (key + ".json")
    text = u["spoken_text"]
    hit = False
    if meta.is_file():
        try:
            rec = read(meta)
            wav = cache / (rec["metrics"]["audio_sha256"] + ".wav")
            raw = cache / (rec["raw_sha256"] + ".original")
            metadata_hash = content_hash(rec["provider_metadata"])
            hit = (rec.get("metadata_sha256", metadata_hash) == metadata_hash and rec["identity"] == identity and
                   digest(raw.read_bytes()) == rec["raw_sha256"] and
                   measure(wav, [], text) == rec["metrics"])
        except (ValueError, KeyError, EOFError, OSError, wave.Error, TypeError):
            pass
    if not hit:
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            folder = Path(tmp)
            wav = folder / "speech.wav"
            original = folder / "original"
            if name == "doubao":
                segments = []
                if "greek_ssml_evidence" in req:
                    data, words = doubao.synthesize(req, alignment_receipt=segments)
                else:
                    data, words = doubao.synthesize(req)
                write_wave(wav, data)
                details = dict(original_sample_rate=SR, alignment_events=words, original_format="s16le")
                if segments:
                    details["alignment_segments"] = segments
                    if all(segment.get("text") for segment in segments):
                        details["provider_normalized_text"] = "".join(segment["text"] for segment in segments)
            else:
                data, details = qwen.synthesize(req["body"])
            original.write_bytes(data)
            if name == "qwen":
                subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(original),
                                "-ac", "1", "-ar", str(SR), "-c:a", "pcm_s16le", str(wav)], check=True)
            metrics = measure(wav, [], text)
            rec = dict(identity=identity, metrics=metrics, provider_metadata=details, raw_sha256=digest(data))
            raw = cache / (rec["raw_sha256"] + ".original")
            dest = cache / (metrics["audio_sha256"] + ".wav")
            os.replace(original, raw)
            os.replace(wav, dest)
            wav = dest
    # Recompute derived boundaries even on an old cache hit. Only the raw
    # service response and the submitted text can justify a new mapping.
    details = rec["provider_metadata"]
    events, status = mapped_events(text, rules, details, rec["metrics"]["duration_s"])
    text_check = provider_text_check(text, rules, details)
    mappings = rule_positions(text, rules, req["body"], text_check["text"], details.get("alignment_events", []))
    if text_check["status"] == "needs_review" and events:
        events, status = [], "unmapped_provider_events"
    elif events and any(m.get("word_timing_status") == "nominal_glyph_window_unfit_for_anchor" for m in mappings):
        # Keep all original times in cache and per-term receipts. The renderer
        # must not treat a nominal window as a measured onset of the diphthong.
        events, status = [], "nominal_glyph_window_unfit_for_anchor"
    derived = dict(events=events, events_sha256=content_hash(events), alignment_status=status,
                   metadata_sha256=content_hash(details))
    if any(rec.get(k) != v for k, v in derived.items()):
        rec.update(derived)
        save(meta, rec)
    return dict(**rec["metrics"], utterance_id=u["id"], tts_text=u["tts_text"], spoken_text=text,
                voice=voice, rate=rate, reading_profile=profile, model=PROVIDERS[name].MODEL,
                provider=name, voice_profile_id=f"{name}/{voice}/zh-classroom-v1",
                pronunciation_strategy=u.get("pronunciation_strategy","native_sentence"),
                reading_hash=reading_hash(u, name, req.get("greek_ssml_evidence") or req.get("reading_evidence")),
                submitted_controls=rules, request_hash=key,
                **({"reading_evidence": req["reading_evidence"]} if "reading_evidence" in req else {}),
                **({"greek_ssml_evidence": req["greek_ssml_evidence"]} if "greek_ssml_evidence" in req else {}),
                provider_text_check=text_check,
                pronunciation_mappings=mappings,
                raw_audio_path=raw.relative_to(root).as_posix(), raw_sha256=rec["raw_sha256"],
                audio_path=wav.relative_to(root).as_posix(), cache_key=key, cache_hit=hit,
                events=rec["events"], events_sha256=rec["events_sha256"], bookmarks=[],
                alignment_status=rec["alignment_status"], alignment_granularity=(
                    "provider_word_or_character" if rec["events"] else "measured_utterance"),
                audio_anchor_source="provider_boundary" if rec["events"] else "measured_pcm")
