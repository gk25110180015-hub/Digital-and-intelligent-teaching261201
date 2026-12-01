"""Compare Doubao native pronunciations in one Chinese sentence and one voice.

From engine/: PYTHONPATH=. python examples/m1/probe_phi.py OUTPUT [--reference reviewed-phi.wav]
"""
import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path

from handwriting_board.narration_audio import write_wave
from handwriting_board.providers import doubao


CARRIER = "取 phi 一作为下边界。"
STYLE = "用普通话向大学生讲解数学，语气自然，读准变量和术语。"
GUIDE = "讲到数学字母 phi 时只读一个音节，先发清辅音 f，再滑向英文 eye 的双元音，与 sigh 押韵。"
TRIALS = [
    ("prior-fie", "alias", "fie", ""),
    ("alias-fye", "alias", "fye", GUIDE),
    ("alias-fai", "alias", "fai", GUIDE),
    ("alias-japanese", "alias", "ファイ", GUIDE),
    ("tone-fai1", "pinyin", "fai1", GUIDE),
    ("reference-fight", "literal", "fight", ""),
    ("reference-feet", "literal", "feet", ""),
    ("reference-five", "literal", "five", ""),
    ("reference-feed", "literal", "feed", ""),
]


def probe(out, reference, speed=1.0, only=None):
    out.mkdir(parents=True, exist_ok=True)
    if reference:
        shutil.copyfile(reference, out / "archive-course-phi.wav")
    for name, kind, value, guide in TRIALS:
        if only and name not in only:
            continue
        text = CARRIER if kind != "literal" else CARRIER.replace("phi", value)
        target = "phi" if kind != "literal" else value
        start = text.index(target)
        rules = [] if kind == "literal" else [
            dict(start=start, end=start+len(target), text=target, kind=kind, value=value)]
        req = doubao.build_request(text, rules=rules, instructions=[STYLE] + ([guide] if guide else []), speed=speed)
        path = out / (name+".json")
        if path.exists():
            old = json.loads(path.read_text(encoding="utf8"))
            if old.get("request") == req and old.get("status") == "ok" and (out / (name+".wav")).exists():
                continue
        row = {"name": name, "request": req, "kind": kind, "value": value}
        try:
            pcm, words = doubao.synthesize(req)
            write_wave(out / (name+".wav"), pcm)
            row.update(status="ok", words=words, samples=len(pcm)//2, pcm_sha256=hashlib.sha256(pcm).hexdigest())
            # Use the two invariant parts of the utterance. A span that crosses
            # a service boundary is never cropped by an invented timestamp.
            clean = lambda t: re.sub(r"[^\w\u3040-\u30ff]", "", t).casefold()
            left = clean(text[:start])
            right = clean(text[start+len(target):])
            tokens = [clean(w["text"]) for w in words]
            joined = "".join(tokens)
            if joined.startswith(left) and joined.endswith(right):
                stops = [0]
                for token in tokens:
                    stops.append(stops[-1]+len(token))
                end = len(joined)-len(right)
                hits = [i for i, token in enumerate(tokens) if token and
                        len(left) <= stops[i] < stops[i+1] <= end]
                if hits and stops[hits[0]] == len(left) and stops[hits[-1]+1] == end:
                    lo = words[hits[0]]["start_ms"]*24
                    hi = words[hits[-1]]["end_ms"]*24
                    if 0 <= lo < hi <= len(pcm)//2:
                        write_wave(out / (name+"-word.wav"), pcm[2*lo:2*hi])
                        row.update(word_span_samples=[lo, hi], returned_token=joined[len(left):end])
        except (ValueError, RuntimeError, OSError) as exc:
            row.update(status="provider_failed", error=str(exc))
        path.write_text(json.dumps(row, ensure_ascii=False, indent=2), encoding="utf8")
        print(name, row["status"], row.get("returned_token"), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--speed", type=float, default=1.0)
    parser.add_argument("--only", nargs="+", choices=[trial[0] for trial in TRIALS])
    args = parser.parse_args()
    probe(args.out, args.reference, args.speed, args.only)
