"""Exercise a one-span repair on an isolated copy, then check all neighboring assets."""
import argparse
import shutil
from pathlib import Path
from handwriting_board.narration_audio import read_wave, synthesize, write_wave
from handwriting_board.narration_render import schedule
from handwriting_board.storage import read, save


def verify(source, dest):
    initial = read(source/"narration/audio_bundle.json")
    shutil.copytree(source, dest)
    plan_file = dest/"narration/plan.json"
    plan = read(plan_file)
    units = plan["utterances"]
    index = next(i for i,u in enumerate(units) if u["id"]=="p3_03")
    u = units[index]
    span = next(s for s in u["pronunciation_spans"] if s["text"]=="曲线")
    u["native_controls"] = [dict(text="曲线",start=span["start"],end=span["end"],
                                 kind="pinyin",value="qu1 xian4")]
    u["pronunciation_strategy"] = "contextual_sentence_retry"
    u["retry_context"] = units[index-1]["spoken_text"]+" "+units[index+1]["spoken_text"]
    save(plan_file,plan)
    bundle = synthesize(dest, provider=initial["provider_mode"], voice=initial["utterances"][index]["voice"],
                        rate=initial["utterances"][index]["rate"])
    by_id = {a["utterance_id"]: a for a in initial["utterances"]}
    changes = []
    for a in bundle["utterances"]:
        uid = a["utterance_id"]
        old = by_id[uid]
        different = (old["request_hash"],old["pcm_sha256"]) != (a["request_hash"],a["pcm_sha256"])
        if different:
            changes.append(uid)
        if uid!=u["id"] and (different or not a["cache_hit"] or old["audio_path"]!=a["audio_path"]):
            raise ValueError("Unrelated asset regenerated: "+uid)
    if changes != [u["id"]] or bundle["cache_hits"] != len(units)-1:
        raise ValueError("Unexpected retry scope")
    old = by_id[u["id"]]
    new = bundle["utterances"][index]
    if old["pcm_sha256"] == new["pcm_sha256"]:
        raise ValueError("No observed change to the retried recording")
    schedule(dest,quality="preview")
    clips = bundle["utterances"][index-1:index+2]
    write_wave(dest/"retry-with-neighbors.wav",b"".join(read_wave(dest/c["audio_path"])
               + bytes(2*round(24000*units[index-1+i]["pause_after_ms"]/1000)) for i,c in enumerate(clips)))
    save(dest/"retake-proof.json",dict(provider=initial["provider_mode"],changed=changes,
         unchanged=len(units)-1,cache_hits=bundle["cache_hits"],previous=old,current=new,
         purpose="隔离试验：曲线由课程读音 qǔ 切为通用 qū。盲听包沿用课程读音。",
         neighbors=[c["utterance_id"] for c in clips],regenerated_timeline="narration/timeline-preview.json",
         pronunciation_review="pending_listener"))


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("dest", type=Path)
    a=p.parse_args()
    verify(a.source.resolve(),a.dest.resolve())
