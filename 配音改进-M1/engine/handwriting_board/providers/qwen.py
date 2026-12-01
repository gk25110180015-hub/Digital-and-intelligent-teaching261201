"""Qwen Audio 3.0 TTS Plus, one complete utterance per Beijing HTTP request."""
import io
import json
import os
import re
import urllib.error
import urllib.request
import wave
from html import escape
from urllib.parse import urlsplit


MODEL = "qwen-audio-3.0-tts-plus"
DEFAULT_VOICE = "longanlingxin"
PLAN_HOST = "token-plan.cn-beijing.maas.aliyuncs.com"
STANDARD_HOST = "dashscope.aliyuncs.com"
TTS_PATH = "/api/v1/services/audio/tts/SpeechSynthesizer"
CHAT_MODEL = "qwen4-max"
CAPABILITIES = {
    "voices": ("longanlingxin", "longanlufeng"),
    "native_controls": ("pinyin", "cmu", "alias"),
    "instruction": True,
    "timestamps": False,  # Complete-file HTTP mode
}
MAX_AUDIO_BYTES = 32_000_000


def _key():
    value = os.environ.get("QWEN_API_KEY") or os.environ.get("DASHSCOPE_API_KEY")
    if not value or not value.strip():
        raise ValueError("Set QWEN_API_KEY or DASHSCOPE_API_KEY")
    return value.strip()


def _host():
    host = os.getenv("QWEN_API_HOST", STANDARD_HOST).strip()
    if host not in {PLAN_HOST, STANDARD_HOST}:
        raise ValueError("Use a supported Beijing Qwen API host")
    return host


def endpoint():
    return f"https://{_host()}{TTS_PATH}"


def chat_base_url():
    return f"https://{_host()}/compatible-mode/v1"


def build_request(text, spans, voice=DEFAULT_VOICE, *, instruction="", rate=1.0, seed=0):
    if not text.strip() or voice not in CAPABILITIES["voices"]:
        raise ValueError("Empty text or unverified Qwen voice")
    if not 0.5 <= rate <= 2 or type(seed) is not int or not 0 <= seed <= 65535:
        raise ValueError("Invalid rate or seed")
    chunks = []
    offset = 0
    for span in sorted(spans, key=lambda item: item["start"]):
        start, end = span["start"], span["end"]
        if not (offset <= start < end <= len(text)) or text[start:end] != span["text"]:
            raise ValueError("Pronunciation span is stale or overlapping")
        original = escape(text[start:end])
        kind, value = span["kind"], span["value"]
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Empty native pronunciation value")
        if kind == "alias":
            tag = f'<sub alias="{escape(value, quote=True)}">{original}</sub>'
        elif kind in ("pinyin", "cmu"):
            alphabet = "py" if kind == "pinyin" else "cmu"
            if kind == "pinyin":
                sounds = value.split()
                if len(sounds) != end - start or not all(re.fullmatch("[a-züv]+[1-5]", s) for s in sounds):
                    raise ValueError("Qwen pinyin requires one tone-numbered syllable per character")
            tag = f'<phoneme alphabet="{alphabet}" ph="{escape(value, quote=True)}">{original}</phoneme>'
        else:
            raise ValueError(f"Unsupported Qwen pronunciation control {kind!r}")
        chunks.extend((escape(text[offset:start]), tag))
        offset = end
    with_ssml = bool(chunks)
    markup = "<speak>" + "".join(chunks) + escape(text[offset:]) + "</speak>" if with_ssml else text
    params = dict(text=markup, voice=voice, format="wav", sample_rate=24000, rate=rate,
                  enable_ssml=with_ssml, seed=seed)
    if instruction:
        params["instruction"] = instruction
    return {"model": MODEL, "input": params}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _fetch(request, limit, timeout):
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout) as stream:
            data = stream.read(limit + 1)
            length = stream.headers.get("Content-Length")
            if length is not None and len(data) != int(length):
                raise ValueError("Incomplete Qwen HTTP response")
    except urllib.error.HTTPError as exc:
        # Signed download URLs and error payloads can contain credentials.
        code = ""
        try:
            detail = json.loads(exc.read(65536))
            error = detail.get("code") or detail.get("error", {}).get("code")
            if isinstance(error, str) and re.fullmatch(r"[A-Za-z0-9._-]{1,80}", error):
                code = " " + error
        except (ValueError, AttributeError):
            pass
        raise RuntimeError(f"Qwen HTTP {exc.code}{code}") from None
    except OSError as exc:
        raise RuntimeError(f"Qwen network error ({type(exc).__name__})") from None
    if len(data) > limit:
        raise ValueError("Qwen response exceeds size limit")
    return data


def _post_json(url, body, timeout):
    request = urllib.request.Request(url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                     headers={"Authorization": "Bearer " + _key(),
                                              "Content-Type": "application/json"})
    return json.loads(_fetch(request, 8_000_000, timeout))


def synthesize(body, *, timeout=90):
    if body.get("model") != MODEL:
        raise ValueError("Unexpected Qwen TTS model")
    url = endpoint()
    reply = _post_json(url, body, timeout)
    output = reply.get("output", {})
    if output.get("finish_reason") not in (None, "stop"):
        raise ValueError("Incomplete Qwen synthesis")
    audio = output.get("audio") or {}
    media_url = audio.get("url", "")
    parts = urlsplit(media_url)
    if parts.scheme == "http" and parts.hostname and parts.hostname.endswith(".aliyuncs.com"):
        parts = parts._replace(scheme="https")
        media_url = parts.geturl()
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        code = reply.get("code", "")
        if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", code):
            code = "none"
        raise ValueError(f"Qwen audio location unavailable (code={code}, scheme={parts.scheme!r}, "
                         f"output_fields={sorted(output)}, audio_fields={sorted(audio)})")
    data = _fetch(urllib.request.Request(media_url), MAX_AUDIO_BYTES, timeout)
    with wave.open(io.BytesIO(data)) as wav:
        count, rate = wav.getnframes(), wav.getframerate()
        size = wav.getsampwidth() * wav.getnchannels()
        pcm = wav.readframes(min(count, MAX_AUDIO_BYTES))
        # The complete OSS download can retain the synthesizer's streaming
        # RIFF/data length placeholders. Preserve the original file and
        # measure its PCM, accepting only the observed paired sentinel.
        streaming_header = (data[:8] == b"RIFF\xbf\xff\xff\x7f"
                            and data[36:44] == b"data\x9b\xff\xff\x7f")
        if streaming_header:
            count = len(pcm) // size
        if not count or len(pcm) != count * size:
            raise ValueError("Incomplete Qwen WAV")
    return data, {"model": MODEL, "voice": body["input"]["voice"], "request_id": reply.get("request_id"),
                  "original_sample_rate": rate, "original_sample_count": count,
                  "streaming_wav_header": streaming_header,
                  "alignment_events": [], "endpoint": url,
                  "provider_normalized_text": output.get("normalized_text"), "usage": reply.get("usage", {})}


def chat(messages, *, base_url=None, enable_thinking=None, max_tokens=None, timeout=120):
    """Explicit candidate for text, reasoning and image_url content blocks."""
    base = (base_url or chat_base_url()).rstrip("/")
    if base not in {f"https://{host}/compatible-mode/v1" for host in (PLAN_HOST, STANDARD_HOST)}:
        raise ValueError("Use a Beijing Qwen chat endpoint")
    body = {"model": CHAT_MODEL, "messages": messages}
    if enable_thinking is not None:
        body["enable_thinking"] = enable_thinking
    if max_tokens is not None:
        body["max_tokens"] = max_tokens
    return _post_json(base + "/chat/completions", body, timeout)
