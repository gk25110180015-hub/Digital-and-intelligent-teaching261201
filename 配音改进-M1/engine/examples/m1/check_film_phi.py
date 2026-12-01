"""Locate every phi in a rendered film and compare exactly timed decoded word windows."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
from handwriting_board.narration_audio import SR, normalized, read_wave, write_wave
from score_phi import score


def load(path):
    return json.loads(path.read_text(encoding="utf8"))


def check(root, controls, out, quality):
    timeline = load(root/"narration"/f"timeline-{quality}.json")
    bundle = load(root/"narration/audio_bundle.json")
    audio = {u["utterance_id"]:u for u in bundle["utterances"]}
    if timeline["board_revision"] != bundle["board_revision"] or timeline["sample_rate"] != SR:
        raise ValueError("Timeline and bundle are from different revisions or sample clocks")
    out.mkdir(parents=True, exist_ok=False)
    for name in ("fight","feet","five","feed"):
        path = controls / f"reference-{name}-word.wav"
        shutil.copyfile(path, out / path.name)
    if (controls/"archive-course-phi.wav").exists():
        shutil.copyfile(controls/"archive-course-phi.wav", out/"archive-course-phi.wav")
    rows = []
    movies = []
    for group in timeline["groups"]:
        candidates = []
        for cue in group["utterances"]:
            unit = audio[cue["utterance_id"]]
            for match in re.finditer(r"(?<![a-z])phi(?![a-z])|[φϕΦ]", unit["spoken_text"], re.I):
                candidates.append((cue, unit, list(match.span())))
        if not candidates:
            continue
        movie = root / ("video" if quality=="final" else "preview") / group["filename"]
        with movie.open("rb") as handle:
            sha = hashlib.sha256()
            for part in iter(lambda: handle.read(1024*1024), b""):
                sha.update(part)
        pcm = np.frombuffer(subprocess.check_output(["ffmpeg","-nostdin","-v","error","-i",str(movie),
                            "-map","0:a:0","-ac","1","-ar",str(SR),"-f","s16le","-"]), "<i2")
        movies.append(dict(filename=movie.name, sha256=sha.hexdigest(), decoded_samples=pcm.size))
        for cue, unit, span in candidates:
            uid = cue["utterance_id"]
            if (cue["audio_path"] != unit["audio_path"] or cue["audio_sample_count"] != unit["sample_count"]
                    or cue["events"] != unit["events"]):
                raise ValueError("Stale timeline for "+uid)
            rec = load(root/"narration/audio-cache/native"/(unit["request_hash"]+".json"))
            req = rec["identity"]["request"]["body"]
            name = f"{uid}-{span[0]}"
            rule = next((r for r in unit["submitted_controls"] if [r["start"],r["end"]]==span), None)
            row = dict(id=name, film=movie.name, cue=uid, phrase=unit["spoken_text"],
                       spoken_span=span, rule=rule, request_hash=unit["request_hash"],
                       voice=unit["voice"], rate=unit["rate"], voice_settings=req.get("voice_settings",{}))
            if unit.get("repair_provenance"):
                proof=unit["repair_provenance"]
                row.update(actual_realization=proof["method"], original_submitted_rule=row.pop("rule"),
                           donor_pcm_sha256=proof["donor_pcm_sha256"],target_ipa=proof["target_ipa"],
                           reading_record=next(d["record_id"] for d in unit["reading_evidence"]["decisions"] if d["letter"]=="phi"))
            rows.append(row)
            event = next((e for e in unit["events"] if e.get("spoken_span")==span and
                          normalized(e["text"])==normalized(unit["spoken_text"][slice(*span)])), None)
            if event is None:
                row["status"]="no_independent_provider_boundary"
                continue
            start, end = [round(event[key]*SR) for key in ("start_s","end_s")]
            a, b = cue["audio_sample_start"]+start, cue["audio_sample_start"]+end
            source_pcm = np.frombuffer(read_wave(root/unit["audio_path"]), "<i2")[start:end]
            source = source_pcm.astype(float)
            actual = pcm[a:b].astype(float)
            if not len(source) or source.shape!=actual.shape:
                raise ValueError("Out-of-range word window in "+uid)
            rho = np.dot(source,actual)/(np.linalg.norm(source)*np.linalg.norm(actual)+1e-12)
            row.update(encoded_window_samples=[a,b], correlation=round(float(rho),5))
            row["boundary_source"]=event.get("timing_source","provider")
            if unit.get("repair_provenance"):
                donor_record=root/proof["donor_record_path"]
                donor=load(donor_record)
                donor_pcm=read_wave(donor_record.with_suffix(".wav"))
                if hashlib.sha256(donor_pcm).hexdigest()!=proof["donor_pcm_sha256"]:
                    raise ValueError("Selected English asset hash differs")
                ref=np.frombuffer(donor_pcm,"<i2").astype(float)
                if proof["method"] == "context_matched_approved_syllable":
                    edit, = [e for e in proof["edits"] if e["spoken_span"] == span]
                    word_hash = hashlib.sha256(source_pcm.tobytes()).hexdigest()
                    if edit["actual_inserted_syllable_samples"] != [start,end] or word_hash != edit["realized_pcm_sha256"]:
                        raise ValueError("Context-matched syllable differs from the selected realization")
                    row["realized_pcm_sha256"] = word_hash
                    row["source_pronunciation_verdict"] = proof["source_pronunciation_verdict"]
            if unit.get("repair_provenance") and proof["method"] == "same_voice_english_syllable_splice":
                if ref.shape!=actual.shape:
                    raise ValueError("Final repair lacks the complete donor syllable")
                corr=lambda x,y: float(np.dot(x,y)/(np.linalg.norm(x)*np.linalg.norm(y)+1e-12))
                row["full_donor_correlation"]=round(corr(actual,ref),5)
                shift=donor["source_span_samples"][0]-donor["word_window_samples"][0]
                segments={}
                for part in ("fricative","vowel"):
                    left,right=[round(ms*24)-shift for ms in donor["acoustic_landmarks"][part+"_center_span_ms"]]
                    if not 0<=left<right<=len(ref):
                        raise ValueError("Source acoustic landmarks outside syllable")
                    decoded_part,source_part=actual[left:right],source[left:right]
                    segments[part]=dict(samples=right-left,decoded_vs_source_correlation=round(corr(decoded_part,source_part),5),
                        decoded_vs_source_energy_db=round(float(20*np.log10((np.linalg.norm(decoded_part)+1e-9)/(np.linalg.norm(source_part)+1e-9))),2))
                row["decoded_donor_regions"]=segments
            if rho < .95:
                row["status"]="encoded_window_mismatch"
                continue
            write_wave(out/(name+"-word.wav"), pcm[a:b].tobytes())
            row["status"]="measured"
    result = score(out)
    for row in rows:
        if row["status"]=="measured":
            clip = result["clips"][row["id"]]
            row["acoustics"]=clip
            if clip.get("ay_rms_db") is None or clip.get("iy_rms_db") is None:
                row["status"]="insufficient_voicing_or_controls"
            else:
                row["nearer_vowel"]="AY" if clip["ay_rms_db"] < clip["iy_rms_db"] else "IY"
    report = dict(movies=movies, sample_rate=SR, method=result["method"],
                  controls={k:v for k,v in result["clips"].items() if k.startswith(("reference-","archive-"))},
                  windows=rows, occurrences=len(rows), human_listening="pending")
    (out/"film-phi.json").write_text(json.dumps(report,ensure_ascii=False,indent=2), encoding="utf8")
    print(json.dumps([(r["id"],r["status"],r.get("nearer_vowel")) for r in rows], ensure_ascii=False))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("project","controls","output"):
        p.add_argument(name, type=Path)
    p.add_argument("--quality", choices=["preview","final"], default="final")
    args=p.parse_args()
    check(args.project,args.controls,args.output,args.quality)
