"""Build audited, level-matched listening stimuli for the two archived lessons."""
import argparse
import array
import csv
import hashlib
import itertools
import json
import math
from pathlib import Path
import random
import secrets
import shutil
import sys
import tempfile
import unicodedata
import wave


RATE = 24000
CASES = {"formula": "公式篇", "example": "例题篇"}
BASE = "archive"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def wav_pcm(path, expected_hash=None):
    if expected_hash and sha(path.read_bytes()) != expected_hash:
        raise ValueError(f"WAV hash mismatch: {path}")
    with wave.open(str(path), "rb") as handle:
        if (handle.getframerate(), handle.getnchannels(), handle.getsampwidth(),
            handle.getcomptype()) != (RATE, 1, 2, "NONE"):
            raise ValueError(f"Expected 24 kHz mono signed 16-bit PCM: {path}")
        frames = handle.getnframes()
        data = handle.readframes(frames)
        if len(data) != 2 * frames or not frames:
            raise ValueError(f"Truncated/empty WAV: {path}")
        return data


def write_wav(path, pcm):
    with wave.open(str(path), "wb") as handle:
        handle.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        handle.writeframes(pcm)


def transcript_key(text):
    return "".join(c for c in text if not c.isspace() and not unicodedata.category(c).startswith("P"))


def check_archive(project):
    plan, bundle, timeline = [read_json(project / "narration" / name)
                              for name in ("plan.json", "audio_bundle.json", "timeline-final.json")]
    if len({obj["board_revision"] for obj in (plan, bundle, timeline)}) != 1:
        raise ValueError(f"Inconsistent board revision: {project}")
    script = {row["id"]: row for row in plan["utterances"]}
    audio = {row["utterance_id"]: row for row in bundle["utterances"]}
    scheduled = [item for group in timeline["groups"] for item in group["utterances"]]
    if len(script) != len(plan["utterances"]) or len(audio) != len(bundle["utterances"]):
        raise ValueError(f"Duplicate cue ID: {project}")
    if set(script) != set(audio) or set(script) != {r["utterance_id"] for r in scheduled}:
        raise ValueError(f"Inconsistent cue sets: {project}")
    for item in scheduled:
        ident = item["utterance_id"]
        info = audio[ident]
        pcm = wav_pcm(project / info["audio_path"], info["audio_sha256"])
        if (sha(pcm) != info["pcm_sha256"] or
                len(pcm) // 2 != item["audio_sample_count"] or
                info["sample_count"] != item["audio_sample_count"]):
            raise ValueError(f"PCM/timeline mismatch: {ident}")
    return script, audio, {
        "cue_count": len(script), "board_revision": plan["board_revision"],
        "sha256": {p: sha((project / "narration" / p).read_bytes())
                   for p in ("plan.json", "audio_bundle.json", "timeline-final.json")},
        "verified": "file SHA256, decoded PCM SHA256, sample count and timeline cue coverage"
    }


def silence(milliseconds):
    return bytes(round(milliseconds * RATE / 1000) * 2)


def pcm_samples(pcm):
    values = array.array("h")
    values.frombytes(pcm)
    if sys.byteorder != "little":
        values.byteswap()
    return values


def k_filter():
    # ITU-R BS.1770 K-weighting, De Man bilinear transform at the project rate.
    k = math.tan(math.pi * 1681.974450955533 / RATE)
    q = 0.7071752369554196
    vh = 10 ** (3.999843853973347 / 20)
    vb = vh ** 0.4996667741545416
    d = 1 + k / q + k*k
    shelf = ((vh + vb*k/q + k*k)/d, 2*(k*k - vh)/d, (vh - vb*k/q + k*k)/d,
             2*(k*k-1)/d, (1-k/q+k*k)/d)
    k = math.tan(math.pi * 38.13547087602444 / RATE)
    q = 0.5003270373238773
    d = 1 + k / q + k*k
    return shelf, (1, -2, 1, 2*(k*k-1)/d, (1-k/q+k*k)/d)


def loudness(pcm):
    """Mono integrated loudness with 400 ms blocks, 75% overlap, absolute/relative gates."""
    (a,b,c,d,e), (f,g,h,i,j) = k_filter()
    x1 = x2 = y1 = y2 = z1 = z2 = total = 0.
    chunks = []
    samples = pcm_samples(pcm)
    for idx, x in enumerate(samples, 1):
        y = a*x + b*x1 + c*x2 - d*y1 - e*y2
        z = f*y + g*y1 + h*y2 - i*z1 - j*z2
        x2,x1,y2,y1,z2,z1 = x1,x,y1,y,z1,z
        total += z*z
        if idx % (RATE // 10) == 0:
            chunks.append(total / (32768**2 * (RATE // 10)))
            total = 0.
    blocks = [sum(chunks[n:n+4]) / 4 for n in range(len(chunks)-3)]
    absolute = 10 ** ((-70 + 0.691) / 10)
    gated = [p for p in blocks if p > absolute]
    if not gated:
        raise ValueError("No measurable speech in stimulus")
    limit = max(absolute, sum(gated) / len(gated) * 0.1)
    gated = [p for p in gated if p >= limit]
    return -0.691 + 10*math.log10(sum(gated) / len(gated)), max(abs(n) for n in samples)/32768


def gain_pcm(pcm, db):
    gain = 10 ** (db/20)
    out = array.array("h", (round(n*gain) for n in pcm_samples(pcm)))
    if sys.byteorder != "little":
        out.byteswap()
    return out.tobytes()


def candidate_units(directory):
    rows = read_json(directory / "manifest.json")["units"]
    by_id = {row["id"]: row for row in rows}
    if len(by_id) != len(rows):
        raise ValueError(f"Duplicate candidate unit: {directory}")
    return by_id


def assemble(pages, groups, dirs, script, audio):
    tracks = {}
    evidence = {}
    candidates = {arm: candidate_units(directory) for arm, directory in dirs.items()}
    for case in CASES:
        selected = [g for g in groups if g["case"] == case]
        expected = [f"p{1 if case == 'formula' else 3}_{n:02}" for n in
                    range(1, (16 if case == "formula" else 14)+1)]
        if [cue for u in selected for cue in u["cue_ids"]] != expected:
            raise ValueError(f"Incomplete or reordered frozen case: {case}")
        tracks[case] = {arm: bytearray() for arm in [BASE, *dirs]}
        evidence[case] = []
        for unit in selected:
            ids = unit["cue_ids"]
            ident = ids[0]
            if ident != unit["id"] or transcript_key(unit["text"]) != transcript_key(
                    "".join(script[k]["spoken_text"] for k in ids)):
                raise ValueError(f"Frozen transcript differs from archived script: {ident}")
            record = {**unit, "source_cues": [], "candidate_units": {}}
            for cue in ids:
                row = audio[cue]
                start = len(tracks[case][BASE]) // 2
                tracks[case][BASE].extend(wav_pcm(pages / row["audio_path"], row["audio_sha256"]))
                pause = script[cue]["pause_after_ms"] if cue != expected[-1] else 0
                tracks[case][BASE].extend(silence(pause))
                record["source_cues"].append({
                    "cue_id": cue, "source_text": script[cue]["spoken_text"], "start_sample": start,
                    "pause_after_ms": pause,
                    **{k: row[k] for k in ("audio_sha256", "sample_count", "provider", "voice", "audio_path")}
                })
            for arm, directory in dirs.items():
                row = candidates[arm].get(ident)
                if not row or row.get("text") != unit["text"] or not all(
                        row.get(k) for k in ("model", "voice", "audio_sha256")):
                    raise ValueError(f"Missing or inconsistent candidate provenance: {arm}/{ident}")
                start = len(tracks[case][arm]) // 2
                wav = wav_pcm(directory / f"{ident}.wav", row["audio_sha256"])
                tracks[case][arm].extend(wav)
                pause = script[ids[-1]]["pause_after_ms"] if ids[-1] != expected[-1] else 0
                tracks[case][arm].extend(silence(pause))
                record["candidate_units"][arm] = {
                    **{k: row[k] for k in ("audio_sha256", "model", "voice")},
                    "start_sample": start, "sample_count": len(wav)//2, "pause_after_ms": pause
                }
            evidence[case].append(record)
    return tracks, evidence


def csv_write(path, header, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(header)
        writer.writerows(rows)


def forms(public, codes, rng):
    participants = ("T1", "T2", "S1", "S2", "S3")
    offsets = {}
    for case in CASES:
        labels = list(codes[case])
        rng.shuffle(labels)
        offsets[case] = labels
    rating = []
    pref = []
    for n, person in enumerate(participants):
        cases = list(CASES) if n % 2 == 0 else list(reversed(CASES))
        for case in cases:
            labels = offsets[case]
            off = n % len(labels)
            order = labels[off:] + labels[:off]
            for j, label in enumerate(order, 1):
                rating.append([person, CASES[case], j, label, "", "", "", "", "", ""])
            for l, r in itertools.combinations(order, 2):
                pref.append([person, CASES[case], l, r, "", ""])
    csv_write(public/"评分.csv", ["听者","材料","播放顺序","代码","自然度1至5","连贯性1至5",
              "节奏1至5","关键误读或数学错误及时间点","妨碍理解的停顿或接缝","其他意见"], rating)
    csv_write(public/"两两偏好.csv", ["听者","材料","候选一","候选二","偏好代码或平局","理由"], pref)
    (public/"听评说明.txt").write_text(
        "T1、T2 供数学教师，S1–S3 供学生。每人复制两份表，各自只填写本人行。先听后核稿，"
        "固定设备和播放音量，按表中顺序听完每篇，再给出两两偏好。可重听并记录时间点。\n"
        "评分 1=严重妨碍理解，3=尚可跟随但有明显问题，5=可直接用于课堂。"
        "核稿时重点听重积分的 chóng、曲线的课程读法 qǔ、作差的 chā、phi 的 /faɪ/、"
        "积分上下限和最终数值十五分之五十二。自然度、连贯性、节奏分别评分。"
        "收齐后按教师和学生分别报告个人分数和均值，按篇汇总偏好和平局；保留关键错读的时间点。\n",
        encoding="utf-8-sig")


def build(args):
    if args.baseline_only == bool(args.candidate):
        raise ValueError("Use --baseline-only or one or more --candidate NAME=DIRECTORY")
    dirs = {}
    for spec in args.candidate:
        arm, sep, directory = spec.partition("=")
        if not arm or not sep or not directory or arm in dirs or arm == BASE:
            raise ValueError("Duplicate/reserved candidate name or missing path")
        dirs[arm] = Path(directory)
    if len(dirs) > 2:
        raise ValueError("This comparison supports two professional candidates plus the archived baseline")
    groups = read_json(args.groups)
    script, audio, audit = check_archive(args.pages)
    probe_dir = args.pages.parent / "probe"
    verification = {"pages": audit}
    if probe_dir.exists():
        verification["probe"] = check_archive(probe_dir)[2]
    tracks, evidence = assemble(args.pages, groups, dirs, script, audio)
    if args.output.exists():
        raise FileExistsError(f"Choose a new output folder: {args.output}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".listen-", dir=args.output.parent))
    try:
        admin = tmp/"组织者"
        admin.mkdir()
        public = tmp/("基线" if args.baseline_only else "听者")
        public.mkdir()
        write_json(admin/"档案核验.json", verification)
        write_json(admin/"来源逐句.json", evidence)
        write_json(admin/"分组冻结.json", groups)
        seed = args.seed or secrets.token_hex(16)
        rng = random.Random(seed)
        codes = {}
        stats = {}
        for case, case_tracks in tracks.items():
            names = list(case_tracks)
            rng.shuffle(names)
            codes[case] = {chr(ord("A")+i): arm for i,arm in enumerate(names)}
            measured = {arm: loudness(pcm) for arm,pcm in case_tracks.items()}
            # Use one shared target for all arms within a case. Leave 2 dB sample-peak margin.
            target = min([-23.] + [level - 2 - 20*math.log10(peak) for level,peak in measured.values()])
            stats[case] = {}
            for label, arm in codes[case].items():
                pcm = case_tracks[arm]
                level, peak = measured[arm]
                if args.baseline_only:
                    out = pcm
                    gain = 0
                    final_level = level
                else:
                    gain = target - level
                    out = gain_pcm(pcm, gain)
                    final_level = loudness(out)[0]
                    if abs(final_level - target) > 0.2:
                        raise ValueError(f"Loudness mismatch after gain: {case}/{label}")
                filename = CASES[case] + ("-归档基线.wav" if args.baseline_only else f"-{label}.wav")
                write_wav(public / filename, out)
                stats[case][label] = {
                    "file": filename, "samples": len(out)//2, "seconds": len(out)/(2*RATE),
                    "source_lufs": level, "gain_db": gain, "output_lufs": final_level,
                    "source_sample_peak_dbfs": 20*math.log10(peak), "wav_sha256": sha((public/filename).read_bytes())
                }
        (public/"讲稿.txt").write_text("\n\n".join(
            CASES[case]+"\n"+"\n".join(g["text"] for g in groups if g["case"] == case)
            for case in CASES), encoding="utf-8-sig")
        if args.baseline_only:
            forms_dir = tmp/"待用评分表"
            forms_dir.mkdir()
            forms(forms_dir, {case: ["A","B","C"] for case in CASES}, rng)
            (forms_dir/"状态.txt").write_text("三组对照的空白表。当前仅有基线，评分须等待候选音频。",encoding="utf-8")
        else:
            forms(public, codes, rng)
        write_json(admin/"揭盲与电平.json", {
            "status": "baseline_only" if args.baseline_only else "awaiting_human_listeners",
            "layout_seed": seed, "code_to_arm": codes, "audio": stats,
            "level_method": "mono BS.1770 integrated LUFS; one constant gain per excerpt in comparison mode",
            "silence_policy": "original plan pause_after_ms between legacy cues; same pause after each corresponding semantic unit; no visual writing holds",
            "inference_limit": "Each arm includes its own voice and segmentation; listener preferences apply to the complete route."
        })
        tmp.rename(args.output)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp)


if __name__ == "__main__":
    p = argparse.ArgumentParser(__doc__)
    p.add_argument("--pages", type=Path, required=True)
    p.add_argument("--groups", type=Path, default=Path(__file__).with_name("groups.json"))
    p.add_argument("--candidate", action="append", default=[], metavar="NAME=DIR")
    p.add_argument("--baseline-only", action="store_true")
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--seed", help="optional private shuffle seed for reproducing the layout")
    build(p.parse_args())
