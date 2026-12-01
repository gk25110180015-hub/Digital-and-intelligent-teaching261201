"""Test -fi inside complete Chinese teaching sentences, using the original Doubao voice.

PYTHONPATH=. python examples/m1/probe_chinese_phi_carriers.py PROJECT OUTPUT --cues p1_07 --carriers scifi wifi
Add --offline to repeat the analysis from recorded JSONL alignments and PCM.
Add --accepted FILE to compare each vowel with the listener's accepted English -fi WAV.
"""
import argparse
from pathlib import Path
import re
import tempfile

import numpy as np

from examples.m1.extract_phi_donors import SR, locate, read, samples, save, sha, write_wave
from examples.m1.score_phi import vowel_features
from handwriting_board.native_sentence import compile_request, STYLE
from handwriting_board.narration_audio import normalized, content_hash
from handwriting_board.providers import doubao
from handwriting_board.reading_retrieval import DEFAULT_PROFILE


WORDS = {"scifi": "sci-fi", "wifi": "Wi-Fi"}
PHI = re.compile(r"(?<![A-Za-z])phi(?![A-Za-z])", re.I)


def build_probe(row, entry, carrier):
    # Obtain the live instruction from the course KB, even for a pre-RAG baseline.
    # Replace only the target spans (the lab carrier is never published as a lesson).
    u = dict(row, reading_rag=dict(DEFAULT_PROFILE))
    request, voice, rules = compile_request(u, "doubao", entry["voice"], entry["rate"])
    if entry["provider"] != "doubao" or entry["model"] != doubao.MODEL:
        raise ValueError("Expected a Doubao lesson audio bundle")
    trace = request.get("reading_evidence")
    decision = next((d for d in (trace or {}).get("decisions", []) if d["letter"] == "phi"), None)
    if decision is None or decision["phonemes"] != "faɪ":
        raise ValueError("Cue lacks the requested /faɪ/ target: " + u["id"])
    text = u["spoken_text"]
    hits = list(PHI.finditer(text))
    if len(hits) != sum(m["letter"] == "phi" for m in trace["query_spans"]):
        raise ValueError("Expected written-out classroom phi tokens")
    word = WORDS[carrier]
    carrier_text = PHI.sub(word, text)
    controls = []
    for rule in rules:
        if any(m.start() < rule["end"] and rule["start"] < m.end() for m in hits):
            continue
        shift = sum(len(word)-len(m.group()) for m in hits if m.end() <= rule["start"])
        controls.append(dict(rule, start=rule["start"]+shift, end=rule["end"]+shift))
    speed = request["body"]["voice_settings"]["speed"]
    guide = decision["guide"].replace("数学符号 phi", f"英文词 {word} 的末音节")
    request = doubao.build_request(carrier_text, voice=voice, rules=controls, speed=speed, instructions=[
        STYLE, f"整句继续使用自然的中文讲课声线。{word} 按英文词连贯地读两个音节，读完接着讲中文。", guide])
    return request, trace, len(hits)


def word_windows(text, carrier, words):
    # Only accept a whole provider token (or a sequence of whole tokens).
    # A Chinese neighbor bundled into an English token cannot define a safe cut.
    norm = normalized(text)
    labels = [normalized(w["text"]) for w in words]
    if "".join(labels) != norm:
        raise ValueError("Provider transcript differs from submitted Chinese carrier sentence")
    bounds = [0]
    for label in labels:
        bounds.append(bounds[-1]+len(label))
    intervals = []
    for m in re.finditer(normalized(WORDS[carrier]), norm):
        indices = [i for i, label in enumerate(labels) if label and bounds[i] < m.end() and bounds[i+1] > m.start()]
        a,b = indices[0],indices[-1]
        if bounds[a] != m.start() or bounds[b+1] != m.end():
            raise ValueError("Service word interval includes part of another spoken token")
        begin = round(words[a]["start_ms"] * SR/1000)
        end = round(words[b]["end_ms"] * SR/1000)
        fi = next((round(words[i]["start_ms"] * SR/1000) for i in indices
                   if labels[i]=="fi" and bounds[i+1]==m.end()), None)
        intervals.append((begin, end, fi))
    return intervals


def candidate_edits(pcm, rec, carrier):
    intervals = word_windows(rec["request"]["body"]["text"], carrier, rec["words"])
    if len(intervals) != rec["hit_count"]:
        raise ValueError("Unexpected message/word count")
    edits = []
    for begin, end, service_fi in intervals:
        if not (0 <= begin < end <= len(pcm)) or not .18*SR <= end-begin <= 1.80*SR:
            raise ValueError(f"Unusable provider compound duration at samples {begin}..{end}")
        try:
            offset, stop, acoustic = locate(pcm[begin:end], compound=True)
            cut = begin+offset
            vowel_end = begin+stop
            method = "two_vowel_frication_landmarks_in_provider_word"
        except ValueError:
            if service_fi is None:
                raise
            cut, vowel_end = service_fi,end
            method,acoustic = "independent_service_fi_token", {}
        if not (.065*SR <= cut-begin and .12*SR <= vowel_end-cut <= .9*SR):
            raise ValueError("Implausible duration for prefix or final vowel")
        if edits and begin < edits[-1]["word_samples"][1]:
            raise ValueError("Overlapping service intervals")
        edits.append(dict(word_samples=[begin,end], delete_prefix_samples=[begin,cut], retained_samples=[cut,vowel_end],
                          method=method, service_fi_start_sample=service_fi, landmarks=acoustic))
    return edits


def manual_edits(meta, rec, pcm):
    """Reviewed boundaries are tied to the exact carrier recording via PCM SHA."""
    if meta["pcm_sha256"] != rec["pcm_sha256"] or len(meta["edits"]) != rec["hit_count"]:
        raise ValueError("Manual boundaries belong to a different carrier recording or cue")
    previous, rows = 0, []
    for start,fi,stop in meta["edits"]:
        if not all(type(n) is int for n in (start,fi,stop)) or not previous <= start < fi < stop <= len(pcm):
            raise ValueError("Invalid manual start/fi-onset/word-end sample coordinates")
        rows.append(dict(word_samples=[start,stop], delete_prefix_samples=[start,fi], retained_samples=[fi,stop],
                         method="manual_acoustic_boundaries", landmarks={}))
        previous = stop
    return rows


def remove_prefixes(pcm, edits):
    # Join immediately before the fricative using a very short crossfade.
    # Retain the original right transition from the final diphthong into Chinese.
    chunks, previous, shift = [],0,0
    for e in edits:
        begin,fi = e["delete_prefix_samples"]
        fade = min(72, begin-previous, e["retained_samples"][1]-fi)
        chunks.append(pcm[previous:begin-fade])
        if fade:
            weight = np.linspace(0.,1.,fade)
            chunks.append(np.rint(pcm[begin-fade:begin]*(1-weight) + pcm[fi:fi+fade]*weight).astype("<i2"))
        previous = fi+fade
        shift += fi-begin+fade
        e["crossfade_samples"] = fade
        e["edited_fi_samples"] = [fi-shift,e["retained_samples"][1]-shift]
    chunks.append(pcm[previous:])
    return np.concatenate(chunks)


def analyze(folder, rec, carrier, accepted, manual):
    pcm = samples(folder/"carrier.wav")
    if sha(pcm.tobytes()) != rec["pcm_sha256"]:
        raise ValueError("Carrier PCM SHA mismatch")
    report = dict(cue=rec["cue"], carrier=carrier, human_listening="pending", source_pcm_sha256=rec["pcm_sha256"])
    try:
        edits = manual_edits(manual, rec, pcm) if manual else candidate_edits(pcm, rec, carrier)
    except ValueError as err:
        report.update(status="needs_manual_boundaries", reason=str(err))
        return report
    edited = remove_prefixes(pcm, edits)
    write_wave(folder/"edited.wav", edited)
    for i,e in enumerate(edits,1):
        lo,hi=e["retained_samples"]
        clip=folder/f"fi-{i}.wav"
        write_wave(clip,pcm[lo:hi])
        a,b=e["edited_fi_samples"]
        write_wave(folder/f"context-{i}.wav",edited[max(0,a-SR//2):min(len(edited),b+SR//2)])
        e["syllable_pcm_sha256"]=sha(pcm[lo:hi].tobytes())
        if accepted:
            try:
                profile,stats=vowel_features(clip)
                ref,_=vowel_features(accepted)
                e.update(accepted_reference_pcm_sha256=sha(samples(accepted).tobytes()),
                         lpc_distance_rms_db=round(float(np.sqrt(np.mean((profile-ref)**2))),3),
                         candidate_voiced_frames=stats["voiced_frames"])
            except ValueError as exc:
                e["acoustic_comparison_error"]=str(exc)
    report.update(status="audition_ready", source_samples=len(pcm), edited_samples=len(edited),
                  edited_pcm_sha256=sha(edited.tobytes()), edits=edits)
    return report


def probe(project, out, cues, carriers, offline=False, accepted=None, boundaries=None):
    plan = read(project/"narration/plan.json")
    bundle = read(project/"narration/audio_bundle.json")
    if plan["board_revision"] != bundle["board_revision"] or bundle["provider_mode"] != "doubao":
        raise ValueError("Project and Doubao audio bundle mismatch")
    rows = {u["id"]:u for u in plan["utterances"]}
    entries = {e["utterance_id"]:e for e in bundle["utterances"]}
    boundary_set = read(boundaries) if boundaries else {}
    out.mkdir(parents=True,exist_ok=True)
    summary=[]
    for uid in dict.fromkeys(cues):
        for carrier in dict.fromkeys(carriers):
            entry = entries[uid]
            if entry["spoken_text"] != rows[uid]["spoken_text"]:
                raise ValueError("Source plan changed since synthesis: "+uid)
            req,trace,count = build_probe(rows[uid],entry,carrier)
            folder=out/uid/carrier
            folder.parent.mkdir(parents=True,exist_ok=True)
            if not folder.exists():
                if offline:
                    raise ValueError("Missing cached trial: "+str(folder))
                with tempfile.TemporaryDirectory(dir=folder.parent) as temp:
                    stage=Path(temp)/"trial"
                    stage.mkdir()
                    pcm,words=doubao.synthesize(req)
                    write_wave(stage/"carrier.wav",np.frombuffer(pcm,"<i2"))
                    save(stage/"record.json",dict(cue=uid,target_text=rows[uid]["spoken_text"],carrier=carrier,
                         hit_count=count,request=req,request_sha256=content_hash(req),words=words,
                         pcm_sha256=sha(pcm),rate=entry["rate"],voice=entry["voice"],model=entry["model"],
                         retrieval_sha256=trace["selected_evidence_sha256"]))
                    stage.rename(folder)
            rec=read(folder/"record.json")
            if rec["request"]!=req or rec["request_sha256"]!=content_hash(req) or rec["target_text"]!=rows[uid]["spoken_text"]:
                raise ValueError("A different run exists at this output path. Choose a fresh output directory.")
            report=analyze(folder,rec,carrier,accepted,boundary_set.get(f"{uid}/{carrier}"))
            save(folder/"analysis.json",report)
            summary.append(dict(cue=uid,carrier=carrier,status=report["status"],reason=report.get("reason")))
            print(summary[-1],flush=True)
    save(out/"summary.json",dict(trials=summary, human_listening="pending"))


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("project",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--cues",nargs="+",default=["p1_07"])
    p.add_argument("--carriers",nargs="+",choices=WORDS,default=list(WORDS))
    p.add_argument("--offline",action="store_true")
    p.add_argument("--accepted",type=Path,help="WAV of the accepted English-context /faɪ/ syllable")
    p.add_argument("--boundaries",type=Path,help='JSON {"p1_07/scifi":{"pcm_sha256":"...","edits":[[word_start,fi_start,word_end],...]}} in 24k samples')
    a=p.parse_args()
    probe(a.project,a.out,a.cues,a.carriers,a.offline,a.accepted,a.boundaries)
