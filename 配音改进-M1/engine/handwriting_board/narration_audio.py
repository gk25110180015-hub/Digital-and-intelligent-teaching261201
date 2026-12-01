"""Verified 24 kHz utterance audio and boundary cache for narrated boards."""
import argparse
import asyncio
import contextlib
import fcntl
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import wave

import numpy as np

from .storage import read, save

SR = 24000
EDGE_VERSION = "7.3.1"
DEFAULT_VOICE = "zh-CN-XiaoxiaoNeural"
EDGE_LIB = Path(__file__).resolve().parents[1] / ".tools" / "narration-tts"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def content_hash(value):
    return digest(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode())


def normalized(text):
    return "".join(c.casefold() for c in unicodedata.normalize("NFKC", text)
                   if not c.isspace() and not unicodedata.category(c).startswith("P"))


def read_wave(path):
    with wave.open(str(path), "rb") as audio:
        if (audio.getframerate(), audio.getnchannels(), audio.getsampwidth(), audio.getcomptype()) != (SR, 1, 2, "NONE"):
            raise ValueError(f"Expected mono 24 kHz PCM16 at {path}")
        pcm = audio.readframes(audio.getnframes())
        if not pcm or len(pcm) != 2 * audio.getnframes():
            raise ValueError(f"Truncated or empty utterance at {path}")
        return pcm


def write_wave(path, pcm):
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, SR, 0, "NONE", "not compressed"))
        out.writeframes(pcm)


class ReferenceBank:
    """Verify the carrier WAVs and every extracted PCM span before reuse."""

    def __init__(self, directory):
        self.entries = {}
        directory = Path(directory)
        source = directory / "数学配音样例_口语与时间轴.json"
        data = read(source)
        tracks = {}
        for carrier in data["audio_tracks"]:
            name = Path(carrier["filename"]).name
            sources = [f for f in (directory / name, directory / "参考原始音轨" / name) if f.is_file()]
            if len(sources) != 1 or digest(sources[0].read_bytes()) != carrier["sha256"]:
                raise ValueError(f"Reference track hash mismatch or ambiguous source: {name}")
            tracks[carrier["id"]] = read_wave(sources[0])
        for seg in [*data["main_audio_segments"], *data["stroke_probe"]["clips"]]:
            start, count = seg["sample_start"], seg["sample_count"]
            pcm = tracks[seg["track_id"]][2*start:2*(start+count)]
            if start < 0 or count <= 0 or len(pcm) != 2*count or digest(pcm) != seg["pcm_sha256"]:
                raise ValueError(f"Reference PCM checksum mismatch: {seg['id']}")
            if seg["id"] in self.entries:
                raise ValueError(f"Duplicate reference segment: {seg['id']}")
            self.entries[seg["id"]] = (seg, pcm)

    def match(self, utterance, voice, rate):
        source = self.entries.get(utterance.get("reference_id", utterance["id"]))
        if source:
            segment, _ = source
            if (segment["text"], segment["voice"], segment["rate"]) == (utterance["tts_text"], voice, rate):
                return source
        return None


def measure(wav, events, text):
    raw = read_wave(wav)
    samples = np.frombuffer(raw, dtype="<i2").astype(np.int32)
    peak = int(np.abs(samples).max())
    if peak == 0:
        raise ValueError("Audio contains only silence")
    last = 0.0
    for ev in events:
        start, end = ev["start_s"], ev["end_s"]
        if not (last <= start < end <= len(samples)/SR + 1/SR):
            raise ValueError("Speech boundary lies outside PCM or out of order")
        last = start
    if events and normalized("".join(e["text"] for e in events)) != normalized(text):
        raise ValueError(f"Speech boundary text differs from submitted text: {text}")
    return {"audio_sha256": digest(wav.read_bytes()), "pcm_sha256": digest(raw),
            "sample_rate": SR, "sample_count": len(samples), "duration_s": len(samples)/SR,
            "peak_dbfs": round(20*math.log10(peak/32768), 4),
            "clipped_samples": int(np.count_nonzero((samples == 32767) | (samples == -32768)))}


async def edge_worker(request):
    import edge_tts
    version = importlib.metadata.version("edge-tts")
    if version != EDGE_VERSION:
        raise ValueError(f"Expected edge-tts {EDGE_VERSION}, found {version}")
    text, voice, rate = (request[k] for k in ("tts_text", "voice", "rate"))
    folder = Path(request["folder"])
    events = []
    speech = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary",
                                  connect_timeout=15, receive_timeout=45)
    with (folder/"speech.mp3").open("wb") as out:
        async for message in speech.stream():
            if message["type"] == "audio":
                out.write(message["data"])
            elif message["type"] == "WordBoundary":
                events.append(dict(message, start_s=message["offset"]/10_000_000,
                                   end_s=(message["offset"]+message["duration"])/10_000_000))
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(folder/"speech.mp3"),
                    "-ac", "1", "-ar", str(SR), "-c:a", "pcm_s16le", str(folder/"speech.wav")], check=True)
    save(folder/"events.json", events)


def online(folder, tts_text, voice, rate):
    env = os.environ.copy()
    if EDGE_LIB.is_dir():
        env["PYTHONPATH"] = os.pathsep.join([str(EDGE_LIB), str(Path(__file__).resolve().parents[1]), env.get("PYTHONPATH","")])
    request = json.dumps(dict(tts_text=tts_text, voice=voice, rate=rate, folder=str(folder)))
    for attempt in range(2):
        try:
            subprocess.run([sys.executable, "-m", __spec__.name, "--edge-worker"], input=request,
                           text=True, env=env, check=True, timeout=95)
            return read(folder/"events.json")
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            if attempt:
                raise


@contextlib.contextmanager
def audio_lock(folder):
    with (folder/".audio.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def local_recording(root, u, voice, rate):
    # Optional per-utterance, content-verified recordings for a locally revised reading.
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", u["id"]):
        return None
    base = root/"narration"/"recordings"
    info = base/(u["id"]+".json")
    if not info.is_file():
        return None
    meta = read(info)
    if (meta["text"],meta["voice"],meta["rate"]) != (u["tts_text"],voice,rate):
        return None
    pcm = read_wave(base/(u["id"]+".wav"))
    if digest(pcm) != meta["pcm_sha256"] or content_hash(meta["events"]) != meta["events_sha256"]:
        raise ValueError("Local recording does not match its sidecar hashes")
    return meta,pcm


def local_espeak():
    exe = shutil.which("espeak-ng")
    if not exe:
        exe = Path(__file__).resolve().parents[1]/".tools/narration-espeak/usr/bin/espeak-ng"
    if not Path(exe).is_file():
        raise RuntimeError("Install espeak-ng for the offline Mandarin backend")
    version = subprocess.check_output([str(exe),"--version"],text=True).split("Data at:")[0].strip()
    return str(exe),version


def synthesize_local(folder, text, rate):
    exe,_ = local_espeak()
    if not re.fullmatch(r"[+-]?\d+%",rate):
        raise ValueError("Expected a signed percent rate for local speech")
    speed=round(160*(1+int(rate[:-1])/100))
    if not 80<=speed<=300:
        raise ValueError("Local Mandarin rate outside supported range")
    raw = folder/"local.wav"
    subprocess.run([exe, "-v","cmn","-s",str(speed),"-w",str(raw),"--stdin"],input=text.encode("utf8"),check=True)
    subprocess.run(["ffmpeg","-nostdin","-v","error","-y","-i",str(raw),"-ar",str(SR),"-ac","1",
                    str(folder/"speech.wav")],check=True)
    return []


def cached_utterance(root, cache, u, provider, voice, rate, bank, profile, library=None):
    explicit = [s for s in u.get("pronunciation_spans", []) if s.get("explicit_pronunciation")]
    if explicit:
        from .narration_pronunciation_audio import make_recording, compose_new_reading, matches_original
        original = bank.entries.get(u.get("reference_id", u["id"])) if bank else None
        if (original and original[0]["voice"] == voice and original[0]["rate"] == rate
                and matches_original(u,original[0])):
            source = make_recording(u, original, root, library)
        elif provider == "reference":
            raise ValueError(f"{u['id']}: reference-only mode requires a matching reference recording")
        else:
            source = compose_new_reading(root, u, voice, rate, provider, library)
    else:
        source = bank.match(u, voice, rate) if bank else None
    if not source and provider in ("reference","auto","local-auto"):
        source = local_recording(root,u,voice,rate)
    if not source and u.get("protected_terms") and provider != "reference":
        from .narration_pronunciation_audio import authored_reading, compose_new_reading
        reading = authored_reading(u, library)
        if reading.get("protected_terms"):
            source = compose_new_reading(root,reading,voice,rate,provider,library)
    lexical = bool(source and source[0].get("provider")=="reviewed-term-splice")
    if not source and provider == "reference":
        raise ValueError(f"{u['id']}: no matching recorded text, voice and rate; choose auto or edge-preview for new speech")
    identity = {"cache_schema": 1, "tts_text": u["tts_text"], "rate": rate, "voice": voice,
                "provider": "edge-tts", "provider_version": EDGE_VERSION, "language": "zh-CN",
                "reading_profile": profile, "source": "reference_pcm" if source else "live_edge"}
    if source:
        ref, pcm = source
        identity.update(source_pcm_sha256=ref["pcm_sha256"], source_event_hash=content_hash(ref["events"]),
                        provider_version=ref["version"], provider=ref["provider"])
    if not source and provider=="local-auto":
        _, version = local_espeak()
        identity.update(source="local_tts",provider="espeak-ng",provider_version=version,voice="cmn")
    if provider=="azure" and not source:
        from .narration_azure import azure_config
        sdk,_,region=azure_config()
        identity.update(source="live_azure",provider="azure-speech",provider_version=sdk.__version__,region=region)
    if lexical:
        identity["source"] = "measured_term_splice"
    key = content_hash(identity)
    wav, meta = cache/(key+".wav"), cache/(key+".json")
    hit = False
    if meta.is_file() and wav.is_file():
        try:
            rec = read(meta)
            hit = (rec["cache_key"] == key and rec["identity"] == identity
                   and content_hash(rec["events"]) == rec["events_sha256"]
                   and measure(wav, rec["events"], identity["tts_text"]) == rec["metrics"])
        except (OSError, ValueError, KeyError, wave.Error, EOFError, TypeError):
            pass
    if not hit:
        with tempfile.TemporaryDirectory(dir=cache) as temp:
            folder = Path(temp)
            bookmarks=[]
            if source:
                write_wave(folder/"speech.wav", pcm)
                events = ref["events"]
            elif provider=="azure":
                from .narration_azure import synthesize_azure
                events,bookmarks=synthesize_azure(folder,u["tts_text"],voice,rate)
            elif provider=="local-auto":
                events = synthesize_local(folder, u["tts_text"],rate)
            else:
                events = online(folder, u["tts_text"], voice, rate)
            metrics = measure(folder/"speech.wav", events, u["tts_text"])
            rec = dict(identity=identity, cache_key=key, bookmarks=bookmarks, events=events, events_sha256=content_hash(events), metrics=metrics)
            os.replace(folder/"speech.wav", wav)
            save(meta, rec)
    return dict(**identity, **rec["metrics"], utterance_id=u["id"], audio_path=str(wav.relative_to(root)),
                cache_key=key, events=rec["events"], events_sha256=rec["events_sha256"],
                bookmarks=rec.get("bookmarks",[]), cache_hit=hit, alignment_granularity="provider_word_or_phrase" if rec["events"] else "measured_utterance",
                audio_anchor_source=("measured_splice_and_provider" if lexical else
                                     "provider_boundary" if rec["events"] else "measured_pcm"))


def synthesize(project, provider=None, reference=None, voice=None, rate="-8%", term_library=None):
    """Build the per-project audio bundle. Auto uses exact recordings and synthesizes edits."""
    root = Path(project).resolve()
    if root.is_file():
        root = root.parent
    narration = root/"narration"
    cache = narration/"audio-cache"
    cache.mkdir(parents=True, exist_ok=True)
    with audio_lock(narration):
        plan = read(narration/"plan.json")
        if provider is None:
            if reference is not None or term_library is not None:
                provider = "reference"
            elif "default_provider" in plan:
                provider = plan["default_provider"]
            elif "reused_native_receipts_sha256" in plan:
                # Archived CMU lessons predate default_provider. This marker is
                # written only by the verified Doubao receipt importer.
                if not re.fullmatch(r"[0-9a-f]{64}", str(plan["reused_native_receipts_sha256"])):
                    raise ValueError("Invalid archived Doubao receipt digest")
                provider = "doubao"
            else:
                provider = "reference"
        native = provider in ("doubao", "qwen")
        if not native and provider not in ("reference", "edge-preview", "auto", "local-auto", "azure"):
            raise ValueError(f"Unknown narration provider: {provider}")
        if not native and voice is None:
            voice = DEFAULT_VOICE
        reference = Path(reference or root.parent/"reference")
        bank = ReferenceBank(reference) if provider == "reference" or (provider in ("auto","local-auto") and reference.is_dir()) else None
        utterances = plan["utterances"]
        unresolved = [u["id"] for u in utterances if u.get("needs_reading_review") or not u["spoken_text"].strip()]
        if unresolved:
            raise ValueError(f"Review the following reading(s) before synthesizing: {unresolved}")
        ids = [u["id"] for u in utterances]
        if not ids or len(set(ids)) != len(ids) or any(not u["tts_text"].strip() for u in utterances):
            raise ValueError("Expected distinct nonempty utterances")
        from .narration_pronunciation_audio import load_term_library
        location=narration/"term-library" if term_library is None else Path(term_library)
        library=None
        if native and term_library is not None:
            raise ValueError("The native sentence route accepts pronunciation spans in the plan")
        if not native and (term_library is not None or location.exists() or location.is_symlink()):
            library=load_term_library(location)
        profile = plan.get("dictionary_revision", plan["reading_profile"])
        if native:
            from .native_sentence import cached_sentence
            entries = [cached_sentence(root, cache, u, provider, voice, rate, profile) for u in utterances]
        else:
            entries = [cached_utterance(root, cache, u, provider, voice, rate, bank, profile, library)
                       for u in utterances]
        key = content_hash([[u["id"], u["tts_text"]] for u in utterances])
        bundle = {"schema_version":"1.0", "board_revision":plan["board_revision"], "plan_audio_hash":key,
                  "provider_mode":provider, "sample_rate":SR, "channels":1, "sample_width_bytes":2,
                  "capabilities":{"supports_ssml":provider=="azure",
                                  "supports_bookmarks":any(s["bookmarks"] for s in entries),
                                  "supports_word_boundaries":any(s["events"] for s in entries), "supports_phoneme":False, "supports_mathml":False},
                  "cache_hits":sum(s["cache_hit"] for s in entries),
                  "utterances":entries}
        if native:
            ssml_units = [
                entry["utterance_id"] for entry in entries
                if "greek_ssml_evidence" in entry or any(
                    mapping.get("request_field") == "input.text" for mapping in entry.get("pronunciation_mappings", [])
                )
            ]
            bundle["capabilities"].update(supports_ssml=True, supports_phoneme=True,
                                          native_sentence=True, supports_pinyin=True,
                                          ssml_utterance_ids=ssml_units)
        if library:
            release=library[2]
            bundle["term_library"]={k:release[k] for k in ("version","registry_sha256")}
        if read(narration/"plan.json") != plan:
            raise ValueError("Narration plan changed during synthesis; retry to reuse completed utterances")
        save(narration/"audio_bundle.json",bundle)
        return bundle


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--edge-worker", action="store_true")
    parser.add_argument("--project")
    parser.add_argument("--provider", choices=["reference","auto","edge-preview","local-auto","azure","doubao","qwen"])
    parser.add_argument("--reference")
    parser.add_argument("--term-library", type=Path)
    parser.add_argument("--voice")
    parser.add_argument("--rate", default="-8%")
    args = parser.parse_args()
    if args.edge_worker:
        asyncio.run(edge_worker(json.load(sys.stdin)))
    elif args.project:
        bundle = synthesize(args.project, args.provider, args.reference, args.voice, args.rate, args.term_library)
        print(f'{len(bundle["utterances"])} utterances; {bundle["cache_hits"]} cache hits')
    else:
        parser.error("--project required")
