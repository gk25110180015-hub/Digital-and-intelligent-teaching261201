"""Freeze the active classroom recordings and lookup tables before narration."""
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path
from handwriting_board.narration_audio import read_wave
from handwriting_board.storage import read, save

def freeze(code,run):
    tables=code/"references/math-lexicon"
    bank=code/".tools/narration-pronunciation/terms"
    index=read(tables/"term-audio.json")
    greek=read(tables/"greek-letters.json")
    names=[row["name"] for row in greek["letters"]]
    assert len(names)==len(set(names))==24
    assert all(name in index["terms"] for name in names),set(names)-set(index["terms"])
    active={s["recording"] for s in index["terms"].values()}|{"convert","one","two"}
    release=run/"voice-library"
    if release.exists():
        raise FileExistsError(release)
    with tempfile.TemporaryDirectory(dir=run) as tmp:
        stage=Path(tmp)/"voice-library"
        stage.mkdir()
        for f in tables.iterdir():
            if f.is_file() and f.name!="term-audio.json":
                shutil.copy2(f,stage/f.name)
        index["recordings"]={k:index["recordings"][k] for k in sorted(active)}
        save(stage/"term-audio.json",index)
        assets=[]
        for name in sorted(active):
            src=bank/name
            dest=stage/"terms"/name
            dest.mkdir(parents=True)
            for filename in ("source.json","speech.wav"):
                shutil.copy2(src/filename,dest/filename)
            meta=read(dest/"source.json")
            pcm=read_wave(dest/"speech.wav")
            digest=hashlib.sha256(pcm).hexdigest()
            info=index["recordings"][name]
            assert (digest,meta["voice"],meta["text"])==(info["pcm_sha256"],info["voice"],info["source_text"]),name
            assets.append(dict(recording=name,voice=meta["voice"],pcm_sha256=digest,sample_count=len(pcm)//2))
        manifest=dict(version="zh-classroom-greek-20261125",registry_sha256=hashlib.sha256((stage/"term-audio.json").read_bytes()).hexdigest(),
                      recognition_sha256=hashlib.sha256((stage/"greek-letters.json").read_bytes()).hexdigest(),
                      lexicon_sha256=hashlib.sha256((stage/"zh-calculus.json").read_bytes()).hexdigest(),
                      greek_letters=names,recordings=assets)
        save(stage/"library.json",manifest)
        stage.rename(release)
    for k in ("pages","probe"):
        here=run/k/"narration"
        here.mkdir(exist_ok=True)
        (here/"term-library").symlink_to("../../voice-library",target_is_directory=True)
    return release

if __name__=="__main__":
    print(freeze(*map(Path,sys.argv[1:])))
