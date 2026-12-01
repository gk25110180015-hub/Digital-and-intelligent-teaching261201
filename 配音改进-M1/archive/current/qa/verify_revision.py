"""Verify phrase edits, release provenance and actual AAC samples in the delivered MP4s."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path
import numpy as np
from handwriting_board.narration_audio import read_wave
from handwriting_board.storage import read, save


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def verify(new,old):
    assets=new/"voice-library"
    lib=read(assets/"library.json")
    index=read(assets/"term-audio.json")
    assert lib["registry_sha256"]==sha(assets/"term-audio.json")
    assert len(lib["greek_letters"])==24
    edits=[];movies=[];tokens=[]
    for project in ("pages","probe"):
        now=new/project
        then=old/project
        assert read(now/"qa/narration-final.json")["passed"]
        assert not list((now/"video").glob("*.srt"))
        cfg=read(now/"project.yaml")
        for page in cfg["pages"]:
            assert sha(now/page)==sha(then/page),page
        plan=read(now/"narration/plan.json")["utterances"]
        older=read(then/"narration/plan.json")["utterances"]
        assert [(u["id"],u["spoken_text"]) for u in plan]==[(u["id"],u["spoken_text"]) for u in older]
        audio=read(now/"narration/audio_bundle.json")
        assert audio["term_library"]["registry_sha256"]==lib["registry_sha256"]
        prior={u["utterance_id"]:u for u in read(then/"narration/audio_bundle.json")["utterances"]}
        for u in audio["utterances"]:
            uid=u["utterance_id"]
            if u["pcm_sha256"]!=prior[uid]["pcm_sha256"]:
                edits.append(uid)
        for g in read(now/"narration/timeline-final.json")["groups"]:
            f=now/"video"/g["filename"]
            meta=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-of","json",str(f)]))
            assert [s["codec_type"] for s in meta["streams"]]==["video","audio"]
            pcm=np.frombuffer(subprocess.check_output(["ffmpeg","-v","error","-nostdin","-i",str(f),"-map","0:a:0",
                              "-ac","1","-ar","24000","-f","s16le","-"]),"<i2").astype(float)
            for u in g["utterances"]:
                uid=u["utterance_id"]
                trace=now/"narration/term-splices"/(uid+".json")
                if not trace.is_file():continue
                for s in read(trace)["placements"]:
                    key=s["term_id"]
                    if key not in ("phi","psi"):continue
                    name=index["terms"][key]["recording"]
                    if s["bank_token"]!=name:continue  # attached subscript or helper
                    start=u["audio_sample_start"]+s["start_sample"]
                    end=u["audio_sample_start"]+s["end_sample"]
                    raw=read_wave(assets/"terms"/name/"speech.wav")
                    assert hashlib.sha256(raw).hexdigest()==s["raw_pcm_sha256"]
                    src=np.frombuffer(raw,"<i2")[s["crop_start_sample"]:s["crop_end_sample"]]
                    corr=float(np.corrcoef(src,pcm[start:end])[0,1])
                    assert corr>.96,(uid,key,corr)
                    tokens.append(dict(utterance=uid,letter=key,recording=name,voice=s["voice"],file=f.name,
                                       start_s=start/24000,end_s=end/24000,decoded_r=round(corr,6)))
            movies.append(dict(file=f.name,seconds=g["frames"]/25,sha256=sha(f),
                               equals_previous=sha(f)==sha(then/"video"/f.name)))
    assert set(edits)=={"p1_07","p1_09","p1_13","p1_16","p2_06","p2_10"},edits
    assert [s["letter"] for s in tokens].count("phi")==8 and len(tokens)==12
    result=dict(passed=True,version=lib["version"],changed_utterances=edits,unchanged_utterances=61-len(edits),
                ledger_sha256=lib["registry_sha256"],appearances=tokens,files=movies)
    save(new/"qa/release-check.json",result)
    print([(x["file"],x["seconds"],x["equals_previous"]) for x in movies])
    print("matches:",len(tokens),"correlation minimum:",min(t["decoded_r"] for t in tokens))

if __name__=="__main__":
    verify(*map(Path,sys.argv[1:]))
