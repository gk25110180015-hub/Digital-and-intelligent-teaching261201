"""Produce three whole-sentence Doubao samples for the nine other course-chart letters."""
import argparse
import hashlib
import json
from pathlib import Path

from handwriting_board.greek_ipa import iter_greek
from handwriting_board.narration_audio import SR, read_wave, write_wave
from handwriting_board.native_sentence import cached_sentence, compile_request
from handwriting_board.reading_retrieval import enable_reading_retrieval
from examples.m1.native_greek_edition import inspect_markup


SENTENCES = (
    ("chart-1", "把 α 与 β 相加，结果记作 γ。"),
    ("chart-2", "用 δ 表示误差上限，用 θ 表示夹角，用 λ 表示特征值。"),
    ("chart-3", "π 表示圆周率，ω 表示角频率，Σ 是大写希腊字母。"),
)
# Freeze the requested chart values independently of later retrieval changes.
CHART = {"α":"ˈælfə", "β":"ˈbiːtə", "γ":"ˈɡæmə", "δ":"ˈdeltə", "θ":"ˈθiːtə",
         "λ":"ˈlæmdə", "π":"paɪ", "ω":"ˈəʊmɪɡə", "Σ":"ˈsɪɡmə"}


def run(out, dry_run=False):
    out.mkdir(parents=True,exist_ok=False)
    cache = out/"narration/audio-cache"
    cache.mkdir(parents=True)
    units = [dict(id=uid, spoken_text=text, tts_text=text) for uid,text in SENTENCES]
    enable_reading_retrieval(units)
    report = {"sample_rate":SR, "dry_run":dry_run,
              "human_listening":"pending", "sentences":[]}
    profiles = {u["doubao_greek_ssml"] for u in units}
    if len(profiles) == 1:
        report["profile"] = next(iter(profiles))
    assembled = bytearray()
    seen = []
    for u in units:
        uid,text = u["id"],u["spoken_text"]
        terms = list(iter_greek(text))
        for term in terms:
            if (term["source_id"] != "course-chart" or CHART.get(term["text"]) != term["ipa"]):
                raise ValueError("Sample reading differs from the course chart "+term["text"])
            seen.append(term["text"])
        req,voice,_ = compile_request(u,"doubao",None,"-8%")
        profile=u["doubao_greek_ssml"]
        row = dict(cue=uid,profile=profile,script=text,voice=voice,model=req["body"]["model_id"],rate="-8%",
                   submitted_request=dict(url=req["url"],body=req["body"]),terms=terms,
                   annotations=inspect_markup(text,terms,req["body"],uid,profile))
        report["sentences"].append(row)
        if dry_run:
            continue
        entry = cached_sentence(out,cache,u,"doubao",voice,"-8%","zh-classroom-v1")
        rec = json.loads((cache/"native"/(entry["request_hash"]+".json")).read_bytes())
        if rec["identity"]["request"] != row["submitted_request"]:
            raise ValueError("Cached provider request differs from compiled source "+uid)
        data = read_wave(out/entry["audio_path"])
        digest = hashlib.sha256(data).hexdigest()
        if data != (out/entry["raw_audio_path"]).read_bytes() or digest != entry["raw_sha256"]:
            raise ValueError("Output differs from the provider's original complete PCM "+uid)
        response = rec["provider_metadata"]
        if assembled:
            assembled.extend(bytes(round(.4*SR)*2))
        start = len(assembled)//2
        assembled.extend(data)
        clip = uid+".wav"
        write_wave(out/clip,data)
        row.update(file=clip,pcm_sha256=digest,samples_in_playlist=[start,len(assembled)//2],
                   request_hash=entry["request_hash"],provider_text_check=entry["provider_text_check"],
                   alignment_status=entry["alignment_status"],returned_alignment=response.get("alignment_segments",[]),
                   pronunciation_mappings=entry["pronunciation_mappings"])
    if len(seen) != len(CHART) or set(seen) != set(CHART):
        raise ValueError("Nine distinct chart readings are required")
    if assembled:
        playlist = "希腊字母九项整句试听.wav"
        write_wave(out/playlist,bytes(assembled))
        report.update(playlist=playlist,sentence_gap_s=.4,playlist_samples=len(assembled)//2)
    (out/"chart-sentences.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    if not dry_run and any(row["provider_text_check"]["status"] != "matched" for row in report["sentences"]):
        raise ValueError("Inspect the reported provider transcript and the complete audio before release")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    parser.add_argument("--dry-run",action="store_true",help="Save the exact input and chart selections without calling the service")
    args = parser.parse_args()
    result = run(args.output,args.dry_run)
    print(result.get("playlist","Prepared 3 requests for 9 chart letters"))
