"""Publish a retaken formula film and review the words decoded from the published MP4."""
import argparse
import hashlib
import json
import secrets
import shutil
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

import numpy as np

from handwriting_board.narration_audio import SR, read_wave, write_wave
from handwriting_board.narration_render import _draw_page, _publish_group, schedule
from handwriting_board.render import encoder, frame_size, read_project


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def stream_hash(path):
    return subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(path),
                                    "-map", "0:v:0", "-c", "copy", "-f", "hash", "-"]).decode().strip()


def frame_schedule(group):
    return [(p["page_id"], p["start_frame"], p["end_frame"],
             [(s["element_id"], s["stroke_id"], s["start_frame"], s["end_frame"]) for s in p["strokes"]])
            for p in group["pages"]]


def publish(old, project):
    root, config, pages = read_project(project)
    base = load(old/"narration/timeline-final.json")
    current = schedule(root, "final")
    if base["board_revision"] != current["board_revision"] or base["fps"] != current["fps"]:
        raise ValueError("Mismatched board revisions or frame rates")
    page_by_id = {p["page_id"]:p for p in pages}
    (root/"logs").mkdir(exist_ok=True)
    (root/"video").mkdir(exist_ok=True)
    result = []
    for previous, group in zip(base["groups"], current["groups"], strict=True):
        name = group["filename"]
        if previous["filename"] != name:
            raise ValueError("Different film groups")
        source = old/"video"/name
        dest = root/"video"/name
        audio = root/group["audio_path"]
        same_board = frame_schedule(previous) == frame_schedule(group)
        same_audio = read_wave(old/previous["audio_path"]) == read_wave(audio)
        if same_audio and same_board:
            if not dest.is_file() or source.read_bytes() != dest.read_bytes():
                shutil.copyfile(source, dest)
        else:
            with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
                folder = Path(tmp)
                clip = source
                if not same_board:
                    clip = folder/"board.mp4"
                    with encoder(clip, frame_size("final"), current["fps"], root/"logs"/"greek-render.log") as emit:
                        for sheet in group["pages"]:
                            _draw_page(root, page_by_id[sheet["page_id"]], sheet, config["settings"], frame_size("final"), emit)
                _publish_group(clip, audio, dest, group, config["settings"].get("narration", {}).get("subtitles", True))
        vid_equal = stream_hash(source) == stream_hash(dest)
        if same_board and not vid_equal:
            raise ValueError("Expected a byte-identical video stream")
        result.append(dict(film=name, retained_board_clock=same_board, retained_video_stream=vid_equal,
                           identical_lossless_soundtrack=same_audio))
    return result


def check(project, out, filename):
    base = project/"narration"
    timeline = load(base/"timeline-final.json")
    rows = {u["utterance_id"]:u for u in load(base/"audio_bundle.json")["utterances"]}
    group, = [g for g in timeline["groups"] if g["filename"] == filename]
    film = project/"video"/filename
    target = out/"豆包-公式篇-φ校音.mp4"
    shutil.copyfile(film, target)
    pcm = np.frombuffer(subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", "-i", str(target),
                        "-map", "0:a:0", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"]), "<i2")
    windows = []
    short_parts = []
    first = None
    for cue in group["utterances"]:
        u = rows[cue["utterance_id"]]
        count = u["spoken_text"].count("phi")
        if not count:
            continue
        words = [e for e in u["events"] if e["text"].casefold() == "phi"]
        if len(words) != count:
            raise ValueError(f"{u['utterance_id']}: missing independent word boundary")
        signal = np.frombuffer(read_wave(project/u["audio_path"]), "<i2")
        t0 = cue["audio_sample_start"]
        if first is None:
            first = (t0, t0+u["sample_count"])
            write_wave(out/"成片原句-φ一和φ二.wav", pcm[slice(*first)].tobytes())
        for word in words:
            lo, hi = [round(word[k]*SR) for k in ("start_s","end_s")]
            a = signal[lo:hi].astype(float)
            b = pcm[t0+lo:t0+hi].astype(float)
            corr = np.dot(a,b) / max(1., np.linalg.norm(a)*np.linalg.norm(b))
            if not np.isfinite(corr) or corr < .95:
                raise ValueError(f"Decoded word at {u['utterance_id']} / {lo} differs from mixed PCM: {corr}")
            following = u["spoken_text"][word["spoken_span"][1]:].lstrip()
            if following[:1] not in {"一", "二"}:
                raise ValueError("Unexpected index in the spoken phrase")
            windows.append(dict(cue=u["utterance_id"], symbol="φ"+following[0],
                                film_sample_range=[int(t0+lo),int(t0+hi)],
                                at_seconds=round((t0+lo)/SR, 4), correlation_decoded_to_master=round(float(corr),5),
                                utterance=u["spoken_text"]))
            short_parts.append(pcm[max(t0,t0+lo-3600):min(t0+u["sample_count"],t0+hi+10560)].tobytes())
    if Counter(w["symbol"] for w in windows) != {"φ一":4, "φ二":4} or len(set(w["cue"] for w in windows)) != 4:
        raise ValueError("Expected eight phi occurrences in the four reviewed cues")
    write_wave(out/"八处连听-含下标.wav", bytes(2*6000).join(short_parts))
    return dict(film=target.name, file_sha256=hashlib.sha256(target.read_bytes()).hexdigest(), sample_rate=SR,
                first_sentence_seconds=[n/SR for n in first], windows=windows, listener_verdict="pending")


def audition(out, native, review):
    uid = review["windows"][0]["cue"]
    trial = load(native/(uid+".json"))
    native_pcm = read_wave(native/(uid+".wav"))
    if (trial["transcript_check"] != "matched" or
            trial["expected_transcript"] != review["windows"][0]["utterance"] or
            hashlib.sha256(native_pcm).hexdigest() != trial["sha256_pcm"]):
        raise ValueError("Native trial and film cue do not match")
    master_pcm = read_wave(out/"成片原句-φ一和φ二.wav")
    choices = [("published_film", master_pcm), ("native_cmu_sentence", native_pcm)]
    if secrets.randbelow(2):
        choices.reverse()
    write_wave(out/"同句盲听-先A后B.wav", bytes(2*SR).join(pcm for _, pcm in choices))
    return dict(cue=uid, order=[name for name,_ in choices], gap_s=1, verdict="pending")


def compare_to_accepted(out, previous, review):
    uid = review["windows"][0]["cue"]
    previous_timeline = load(previous/"narration/timeline-final.json")
    group, = [g for g in previous_timeline["groups"] if any(c["utterance_id"] == uid for c in g["utterances"])]
    cue, = [c for c in group["utterances"] if c["utterance_id"] == uid]
    old_unit, = [u for u in load(previous/"narration/plan.json")["utterances"] if u["id"] == uid]
    if old_unit["spoken_text"] != review["windows"][0]["utterance"]:
        raise ValueError("The two editions do not have the same script")
    old_film = previous/"video"/group["filename"]
    raw = subprocess.check_output(["ffmpeg","-nostdin","-v","error","-i",str(old_film),"-map","0:a:0",
                                   "-ac","1","-ar",str(SR),"-f","s16le","-"])
    lo = cue["audio_sample_start"]
    hi = lo + cue["audio_sample_count"]
    former = raw[lo*2:hi*2]
    latest = read_wave(out/"成片原句-φ一和φ二.wav")
    new_start,new_end = [round(t*SR) for t in review["first_sentence_seconds"]]
    if len(former) != 2*(hi-lo) or len(latest) != 2*(new_end-new_start) or not latest or former == latest:
        raise ValueError("Expected distinct and complete recordings of the same sentence")
    write_wave(out/"同一句-先上版后新版.wav", former + bytes(2*SR) + latest)
    return dict(cue=uid, order=["previous_film","new_film"], previous_samples=hi-lo,
                current_samples=new_end-new_start, previous_film_sha256=hashlib.sha256(old_film.read_bytes()).hexdigest(), gap_s=1)


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("previous", type=Path)
    p.add_argument("project", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--native-trial", type=Path)
    p.add_argument("--compare-previous", action="store_true")
    a=p.parse_args()
    old, project, out = (v.resolve() for v in (a.previous, a.project, a.output))
    if old == project:
        p.error("Pass separate previous and working project directories")
    out.mkdir(parents=True, exist_ok=True)
    renders = publish(old, project)
    report = dict(published=renders, review=check(project,out,"page_01.mp4"))
    if a.native_trial:
        report["blind_comparison"] = audition(out, a.native_trial, report["review"])
    if a.compare_previous:
        report["previous_comparison"] = compare_to_accepted(out, old, report["review"])
    (out/"成片核验.json").write_text(json.dumps(report, ensure_ascii=False, indent=2),encoding="utf-8")
