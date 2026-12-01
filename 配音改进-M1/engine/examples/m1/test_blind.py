"""Integration regression with artificial tones, never used as vendor evaluation audio."""
import array
import csv
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from build_blind import RATE, build, read_json, sha, write_json, write_wav
from summarize_listening import summarize


def fill(path, answers):
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        columns = reader.fieldnames
        rows = list(reader)
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        writer.writerows(dict(row, **answers) for row in rows)


def exercise(pages, temp):
    groups = Path(__file__).with_name("groups.json")
    dirs = []
    for n in (1,2):
        directory = temp / f"fixture{n}"
        directory.mkdir()
        units = []
        sound = array.array("h", (round(2000*n*math.sin(2*math.pi*440*j/RATE)) for j in range(RATE//2)))
        for g in read_json(groups):
            path = directory / (g["id"]+".wav")
            write_wav(path, sound.tobytes())
            units.append(dict(id=g["id"], text=g["text"], model="fixture", voice="fixture",
                              audio_sha256=sha(path.read_bytes())))
        write_json(directory/"manifest.json", {"units":units})
        dirs.append(f"fixture{n}={directory}")
    args = SimpleNamespace(pages=pages,groups=groups,output=temp/"trial",
                           candidate=dirs,baseline_only=False,seed="private-fixture-seed")
    build(args)
    public, key = args.output/"听者", args.output/"组织者"/"揭盲与电平.json"
    assert len(list(public.glob("*.wav"))) == 6
    assert all(b"fixture" not in f.read_bytes() for f in public.iterdir())
    for row in read_json(key)["audio"].values():
        levels = [r["output_lufs"] for r in row.values()]
        assert max(levels)-min(levels) < 0.2
    scores, prefs = public/"评分.csv", public/"两两偏好.csv"
    report = summarize(key,[scores],[prefs])
    assert report["回收状态"]=="待人工听评" and report["评分记录"]==report["偏好记录"]==[0,30]
    fill(scores, {"自然度1至5":"4","连贯性1至5":"3","节奏1至5":"5"})
    fill(prefs, {"偏好代码或平局":"平局"})
    assert summarize(key,[scores],[prefs])["回收状态"]=="已收齐"
    try:
        summarize(key,[scores,scores],[prefs])
    except ValueError:
        pass
    else:
        raise AssertionError("duplicate response accepted")
    (temp/"fixture1"/"p1_03.wav").unlink()
    args.output = temp/"broken"
    try:
        build(args)
    except FileNotFoundError:
        pass
    else:
        raise AssertionError("missing candidate cue accepted")
    assert not args.output.exists()


if __name__ == "__main__":
    with TemporaryDirectory(dir=Path.cwd()) as directory:
        exercise(Path(sys.argv[1]), Path(directory))
    print("Blinding, loudness, complete and incomplete returns, missing-cue rejection: OK")
