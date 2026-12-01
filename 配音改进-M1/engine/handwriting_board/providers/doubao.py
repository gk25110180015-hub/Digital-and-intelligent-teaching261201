"""Doubao Seed TTS 3.0. One JSONL synthesis stream per complete utterance."""

import base64
import json
import math
import os
import re
import uuid
from html import escape
from xml.etree import ElementTree
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener


MODEL = "doubao-seed-tts-3.0"
VOICE = "multi_female_tuanzi_v3_uranus_bigtts"
SAMPLE_RATE = 24000
ENDPOINT = "https://voice.cn-beijing.volces.com/api/v3/text-to-speech/"
INSTRUCTIONS = ("用普通话向大学生讲解数学，语气自然，读准变量和术语。",)
CAPABILITIES = {"pinyin": True, "alias": True, "arpabet": False,
                "instructions": True, "word_alignment": "when returned",
                "ssml_ipa": "request supported; acoustic outcome requires listening"}


def _tone_rules(text, spans):
    # The vendor dictionary matches every occurrence of a term in this utterance.
    rules = {}
    marked = {}
    previous_end = 0
    for span in sorted(spans, key=lambda s: s["start"]):
        start, end, term = span["start"], span["end"], span["text"]
        if not (previous_end <= start < end <= len(text)) or text[start:end] != term:
            raise ValueError("Doubao pronunciation span does not match the utterance")
        previous_end = end
        kind, value = span["kind"], span["value"]
        if kind == "pinyin":
            syllables = value.split()
            if not syllables or not all(re.fullmatch(r"[a-züv:]+[1-5]", s) for s in syllables):
                raise ValueError("Doubao needs space-separated pinyin with tone numbers")
            target = "".join(f"({syllable})" for syllable in syllables)
        elif kind == "alias":
            target = value.strip()
        else:
            raise ValueError(f"Doubao lacks verified support for pronunciation kind {kind!r}")
        if not target or any(c in target + term for c in "/\n\r"):
            raise ValueError("Invalid Doubao pronunciation dictionary entry")
        if term in rules and target != rules[term]:
            raise ValueError(f"Conflicting pronunciations for {term!r} in one utterance")
        rules[term] = target
        marked.setdefault(term, set()).add(start)
    for term, positions in marked.items():
        actual = {m.start() for m in re.finditer(f"(?={re.escape(term)})", text)}
        if positions != actual:
            raise ValueError(f"Doubao would apply {term!r} outside its marked span")
    return [f"{term}/{target}" for term, target in rules.items()]


def _ssml(text, rules):
    parts = ["<speak>"]
    offset = 0
    for rule in sorted(rules, key=lambda r: r["start"]):
        start, end, original = rule["start"], rule["end"], rule["text"]
        if not offset <= start < end <= len(text) or text[start:end] != original:
            raise ValueError("Doubao SSML span is stale or overlapping")
        kind, value = rule["kind"], rule["value"]
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Empty Doubao SSML pronunciation")
        shown = escape(rule.get("ssml_surface", original), quote=False)
        attr = escape(value, quote=True)
        if kind == "alias":
            tag = f'<sub alias="{attr}">{shown}</sub>'
        elif kind in ("ipa", "pinyin") or (kind == "cmu" and rule.get("letter") == "phi"):
            if kind == "pinyin":
                syllables = value.split()
                if len(syllables) != len(original) or not all(re.fullmatch(r"[a-züv:]+[1-6]", s) for s in syllables):
                    raise ValueError("Doubao SSML expects one tone-numbered pinyin syllable per character")
            alphabet = "py" if kind == "pinyin" else kind
            tag = f'<phoneme alphabet="{alphabet}" ph="{attr}">{shown}</phoneme>'
        else:
            raise ValueError(f"Unsupported Doubao SSML pronunciation kind {kind!r}")
        parts.extend((escape(text[offset:start], quote=False), tag))
        offset = end
    parts.extend((escape(text[offset:], quote=False), "</speak>"))
    markup = "".join(parts)
    # Reject invalid XML characters as well as stale span offsets before synthesis.
    ElementTree.fromstring(markup)
    return markup


def build_request(text, *, voice=VOICE, rules=(), instructions=INSTRUCTIONS, speed=1.0, ssml=False):
    if not text.strip() or len(text) > 10000:
        raise ValueError("Doubao requires 1 to 10000 characters")
    if not voice or not 0.5 <= speed <= 2.0 or isinstance(instructions, str):
        raise ValueError("Invalid Doubao voice, speed, or instruction list")
    body = {
        "model_id": MODEL, "text": text, "language_code": "zh",
        "output_format": {"format": "pcm", "sample_rate": SAMPLE_RATE},
        "voice_settings": {"instructions": list(instructions), "speed": speed},
        "enable_subtitle": True,
    }
    if ssml:
        del body["text"]
        body["ssml"] = _ssml(text, rules)
    else:
        tones = _tone_rules(text, rules)
        if tones:
            body["pronunciation_dictionary"] = {"tone": tones}
    return {"url": ENDPOINT + quote(voice, safe="") + "/streaming", "body": body}


def _error(event, api_key):
    details = event.get("error", {})
    if not isinstance(details, dict):
        return "malformed provider error"
    message = " ".join(str(details.get(k, "")) for k in ("code", "message", "request_id"))
    return message.replace(api_key, "[redacted]")[:400]


def _read_stream(response, api_key, *, alignment_receipt=None):
    pcm, words = bytearray(), []
    ready = False
    for line in response:
        if not line.strip():
            continue
        event = json.loads(line)
        kind = event.get("event")
        if kind == "error":
            raise RuntimeError("Doubao synthesis error: " + _error(event, api_key))
        if kind == "ready":
            ready = True
        elif kind == "audio":
            if not ready:
                raise RuntimeError("Doubao audio arrived before ready")
            pcm.extend(base64.b64decode(event["audio"], validate=True))
        elif kind == "alignment":
            if alignment_receipt is not None:
                alignment_receipt.append({k: event[k] for k in ("text", "words", "phonemes") if k in event})
            for w in event["words"]:
                start, end = float(w["startTime"]), float(w["endTime"])
                if not math.isfinite(end) or not 0 <= start <= end:
                    raise RuntimeError("Invalid Doubao alignment interval")
                words.append({"text": w["word"], "start_ms": round(1000 * start),
                              "end_ms": round(1000 * end), "source": "provider"})
        elif kind == "final":
            if event.get("reason") != "TTS_STREAM_FINAL_REASON_CLOSED" or event.get("is_final") is False:
                raise RuntimeError("Doubao returned an unsuccessful final event")
            if not pcm or len(pcm) % 2:
                raise RuntimeError("Doubao did not return complete 16-bit PCM")
            return bytes(pcm), words
    raise RuntimeError("Doubao closed before the final event")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def synthesize(request, *, api_key=None, timeout=90, alignment_receipt=None):
    """Return raw 24 kHz mono s16le and provider word intervals in milliseconds."""
    key = api_key or os.environ.get("DOUBAO_API_KEY")
    if not key:
        raise ValueError("DOUBAO_API_KEY is required")
    if not request["url"].startswith(ENDPOINT) or request["body"]["model_id"] != MODEL:
        raise ValueError("Invalid Doubao endpoint or model")
    body = json.dumps(request["body"], ensure_ascii=False).encode("utf-8")
    req = Request(request["url"], data=body, method="POST",
                  headers={"Content-Type": "application/json", "X-Api-Key": key,
                           "X-Request-Id": str(uuid.uuid4())})
    try:
        with build_opener(_NoRedirect()).open(req, timeout=timeout) as response:
            return _read_stream(response, key, alignment_receipt=alignment_receipt)
    except HTTPError as exc:
        raw = exc.read(8192)
        try:
            detail = _error(json.loads(raw), key)
        except (ValueError, AttributeError):
            detail = "non-JSON error response"
        raise RuntimeError(f"Doubao HTTP {exc.code}: {detail}") from None
