"""Render real classroom cues with retrieved /faɪ/ and native CMU SSML into a separate audition directory."""
import argparse
import copy
import hashlib
import json
import os
import re
from html import escape
from pathlib import Path

from handwriting_board.native_sentence import compile_request, mapped_events
from handwriting_board.narration_audio import normalized, read_wave
from handwriting_board.reading_retrieval import DEFAULT_PROFILE
from probe_doubao_phonemes import run_case, write_wav


def prepare(unit, voice, rate):
    u = copy.deepcopy(unit)
    # Archived classroom plans may precede the retrieval field. Only this trial
    # gets the current course profile; never alter the selected project.
    u.setdefault("reading_rag", dict(DEFAULT_PROFILE))
    req, voice, rules = compile_request(u, "doubao", voice, rate)
    evidence = req["reading_evidence"]
    phi = next(d for d in evidence["decisions"] if d["letter"] == "phi")
    if (phi["variant"], phi["cmu"], phi.get("alias")) != ("en-fai", "F AY1", None):
        raise ValueError("This trial requires the selected en-fai reading with no experimental alias")
    hits = [h for h in evidence["query_spans"] if h["letter"] == "phi"]
    if rules or "pronunciation_dictionary" in req["body"]:
        raise ValueError("Additional controls must be mapped before testing this cue with SSML")
    text = u["spoken_text"]
    pieces = []
    stop = 0
    for h in hits:
        a, b = h["start"], h["end"]
        if not stop <= a < b <= len(text) or text[a:b] != h["text"]:
            raise ValueError("Stale retrieval span")
        pieces.extend([escape(text[stop:a]), f'<phoneme alphabet="cmu" ph="{phi["cmu"]}">{escape(text[a:b])}</phoneme>'])
        stop = b
    pieces.append(escape(text[stop:]))
    return req, voice, hits, "".join(pieces)


def main(plan_path, out, all_cues, dry_run):
    if plan_path.is_dir():
        plan_path = plan_path/"narration"/"plan.json"
    raw = plan_path.read_bytes()
    plan = json.loads(raw)
    source = [u for u in plan["utterances"] if re.search(r"(?<![a-z])phi(?![a-z])",u["spoken_text"],re.I)]
    if not source:
        raise ValueError("No phi cues in selected plan")
    bundle_path = plan_path.with_name("audio_bundle.json")
    audio = {}
    if bundle_path.is_file():
        bundle = json.loads(bundle_path.read_bytes())
        if bundle["provider_mode"] == "doubao":
            audio = {a["utterance_id"]:a for a in bundle["utterances"]}
    out.mkdir(parents=True, exist_ok=False)
    key = None if dry_run else os.environ["DOUBAO_API_KEY"]
    for unit in source if all_cues else source[:1]:
        uid = unit["id"]
        if not re.fullmatch(r"[a-zA-Z0-9_-]+",uid):
            raise ValueError("Invalid cue ID")
        original = audio.get(uid, {})
        req, voice, hits, markup = prepare(unit, original.get("voice"), original.get("rate","-8%"))
        if dry_run:
            req["body"].pop("text")
            req["body"]["ssml"] = "<speak>"+markup+"</speak>"
            row = dict(status="dry_run", payload=req["body"], endpoint=req["url"], voice=voice)
        else:
            row = run_case(out, uid, "zh", unit["spoken_text"], markup, key, request=req, voice=voice)
        raw_align = row.get("alignment_events", [])
        transcript = "".join(a.get("text","") for a in raw_align)
        status = ("not_returned" if not transcript else "matched" if normalized(transcript)==normalized(unit["spoken_text"])
                  else "needs_review")
        words = [dict(text=w["word"], start_ms=round(1000*w["startTime"]), end_ms=round(1000*w["endTime"]))
                 for a in raw_align for w in a.get("words",[])]
        windows = []
        if row.get("samples") and status=="matched":
            events, _ = mapped_events(unit["spoken_text"],[],dict(alignment_events=words),row["samples"]/24000)
            pcm = read_wave(out/(uid+".wav"))
            for seq, hit in enumerate(hits, 1):
                span=[hit["start"],hit["end"]]
                e=next((v for v in events if v["spoken_span"]==span),None)
                win=dict(spoken_span=span, independent_service_interval=e is not None)
                if e:
                    lo,hi=[round(e[t]*24000) for t in ("start_s","end_s")]
                    path=out/f"{uid}-phi-{seq}.wav"
                    write_wav(path,pcm[2*lo:2*hi])
                    win.update(start_sample=lo,end_sample=hi,file=path.name)
                windows.append(win)
        row.update(cue_id=uid, source_plan_sha256=hashlib.sha256(raw).hexdigest(),
                   expected_transcript=unit["spoken_text"], provider_transcript=transcript,
                   transcript_check=status, normalized_expected=normalized(unit["spoken_text"]),
                   normalized_returned=normalized(transcript), retrieval=req["reading_evidence"],
                   phi_windows=windows, human_verdict="pending")
        (out/(uid+".json")).write_text(json.dumps(row,ensure_ascii=False,indent=2),encoding="utf8")
        print(uid,row["status"],status,len(windows),flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("plan", type=Path, help="Current project root or its narration/plan.json")
    p.add_argument("output", type=Path)
    p.add_argument("--all", action="store_true", help="Run all phi classroom cues")
    p.add_argument("--dry-run", action="store_true", help="Write exact payload without contacting the provider")
    a = p.parse_args()
    main(a.plan, a.output, a.all, a.dry_run)
