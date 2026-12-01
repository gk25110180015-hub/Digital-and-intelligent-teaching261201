"""Publish a separate same-voice /faɪ/ repair project from calibrated source PCM.

PYTHONPATH=. python examples/m1/repair_phi.py SOURCE scifi-syllable.json NEW_PROJECT
The donor is copied into the project; the native request stays in the cache as provenance.
"""
import argparse
import copy
import json
from pathlib import Path
import re
import shutil
import tempfile
import numpy as np

from examples.m1.extract_phi_donors import SR, read, samples, save, sha, write_wave
from handwriting_board.reading_retrieval import GreekReadingIndex, DEFAULT_PROFILE


def canonical(obj):
    return sha(json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode())


def loud_level(x):
    bins=len(x)//480
    if not bins:
        raise ValueError("Too little neighboring audio to match levels")
    rms=np.sqrt(np.mean(x[:bins*480].reshape(-1,480).astype(float)**2,axis=1))
    active=rms[rms>max(50,rms.max()*.1)]
    if not len(active):
        raise ValueError("No neighboring speech to match levels")
    return np.percentile(active,70)


def patch_pcm(source, donor, events, occurrences):
    chunks,records=[],[]
    marked={tuple(o["spoken_span"]):o for o in occurrences}
    if len(marked)!=len(occurrences):
        raise ValueError("Duplicate source intervals")
    cursor=shift=0
    updated=copy.deepcopy(events)
    for i,(event,new) in enumerate(zip(events,updated)):
        span=tuple(event.get("spoken_span",[]))
        if span not in marked:
            if shift:
                new.update(start_s=event["start_s"]+shift/SR,end_s=event["end_s"]+shift/SR,
                           timing_source="shifted_provider_boundary")
            continue
        lo,hi=marked.pop(span)["replacement_samples"]
        if not (cursor<=lo<hi<=len(source)) or not (lo<round(event["end_s"]*SR) and hi>round(event["start_s"]*SR)):
            raise ValueError("Bad calibrated interval")
        if (i and round(events[i-1]["end_s"]*SR)>lo) or (i+1<len(events) and round(events[i+1]["start_s"]*SR)<hi):
            raise ValueError("Replacement crosses another service token")
        neighbors=np.r_[source[max(0,lo-SR//2):lo],source[hi:min(len(source),hi+SR//2)]]
        gain=min(np.clip(loud_level(neighbors)/loud_level(donor),.65,1.75),
                 31000/max(1.,np.abs(donor.astype(float)).max()))
        sound=np.rint(donor.astype(float)*gain).astype("<i2")
        # Never time-compress the English diphthong. Retain the original sample
        # clock when it fits. Longer recordings shift later event times exactly.
        n=max(hi-lo,len(sound))
        mixed=np.zeros(n,dtype="<i2")
        mixed[:len(sound)]=sound
        fade=min(96,len(sound)//4,(hi-lo)//4)
        ramp=np.linspace(0,1,fade)
        mixed[:fade]=np.rint(source[lo:lo+fade]*(1-ramp)+mixed[:fade]*ramp)
        mixed[-fade:]=np.rint(mixed[-fade:]*(1-ramp)+source[hi-fade:hi]*ramp)
        chunks.extend([source[cursor:lo],mixed])
        start=lo+shift
        new.update(start_s=start/SR,end_s=(start+len(sound))/SR,timing_source="term_pcm_splice",
                   original_service_interval_s=[event["start_s"],event["end_s"]])
        # Original offsets identify the native output and are no longer a
        # provider observation for the newly inserted audio.
        for k in ("provider_event_span","provider_normalized_span"):
            if k in new:
                new["original_"+k]=new[k]
        records.append(dict(spoken_span=list(span),source_window_samples=[lo,hi],
                  origin_provider_interval_s=[event["start_s"],event["end_s"]],
                  output_window_samples=[start,start+n],actual_inserted_syllable_samples=[start,start+len(sound)],
                  donor_gain_db=round(float(20*np.log10(gain)),3),crossfade_samples=fade,pad_samples=n-len(sound)))
        cursor=hi
        shift+=n-(hi-lo)
    if marked:
        raise ValueError("Missing independent original phi interval")
    chunks.append(source[cursor:])
    return np.concatenate(chunks),updated,records


def derive(source,donor_file,output,windows_file):
    from handwriting_board.native_sentence import reading_hash
    from handwriting_board.narration_audio import measure
    source,output=source.resolve(),output.resolve()
    if output.exists() or output.is_relative_to(source) or source.is_relative_to(output):
        raise ValueError("Choose a new sibling project")
    donor=read(donor_file)
    if donor["carrier"] not in ("wifi","scifi","hifi","rhyme"):
        raise ValueError("Unknown English carrier key")
    donor_path=donor_file.with_suffix(".wav")
    syllable=samples(donor_path)
    carrier_file=donor_file.parent/(donor["carrier"]+".json")
    carrier=read(carrier_file)
    english=carrier_file.with_suffix(".wav")
    raw=samples(english)
    a,b=donor["source_span_samples"]
    if (donor["target_ipa"]!="faɪ" or donor["target_letter"]!="phi" or
        donor["voice"]!=carrier["voice"] or donor["model"]!=carrier["model"] or
        carrier["request"]["body"]["model_id"]!=donor["model"] or
        carrier["request"]["body"]["language_code"]!="en" or
        not carrier["request"]["url"].endswith("/"+donor["voice"]+"/streaming") or
        carrier["pcm_sha256"]!=donor["source_pcm_sha256"] or sha(raw.tobytes())!=donor["source_pcm_sha256"] or
        sha(syllable.tobytes())!=donor["syllable_sha256"] or
        not np.array_equal(raw[a:b],syllable)):
        raise ValueError("English donor/source/voice mismatch")
    windows=read(windows_file)
    bundle=read(source/"narration/audio_bundle.json")
    plan=read(source/"narration/plan.json")
    index=GreekReadingIndex()
    if bundle["provider_mode"]!="doubao" or bundle["board_revision"]!=plan["board_revision"]:
        raise ValueError("Expected a consistent Doubao project")
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent,prefix=".repair-") as temp:
        stage=Path(temp)/"project"
        shutil.copytree(source,stage,ignore=shutil.ignore_patterns("video","preview","logs","final","timeline-*.json","qa"))
        library=stage/"narration/repairs/donor-library"/donor["syllable_sha256"]
        library.mkdir(parents=True)
        for path in (carrier_file,english,donor_file,donor_path):
            shutil.copyfile(path,library/path.name)
        control_report=donor_file.parent/"donor-control-comparison.json"
        if control_report.is_file():
            evidence=read(control_report)
            match=next((c for c in evidence["candidates"] if c["pcm_sha256"]==donor["syllable_sha256"]),None)
            if not match or match["nearer_control_group"]!="AY":
                raise ValueError("Selected donor does not match the AY controls")
            shutil.copyfile(control_report,library/control_report.name)
        records={u["utterance_id"]:u for u in bundle["utterances"]}
        audit=[]
        for u in plan["utterances"]:
            query=dict(u,reading_rag=dict(DEFAULT_PROFILE))
            _,_,trace=index.augment(query,[])
            if not trace:
                continue
            phi=[m for m in trace["query_spans"] if m["letter"]=="phi"]
            if not phi:
                continue
            uid=u["id"]
            if not re.fullmatch(r"[A-Za-z0-9_-]+",uid):
                raise ValueError("Invalid repair cue identifier")
            entry=records[uid]
            selection=next(d for d in trace["decisions"] if d["letter"]=="phi")
            if (selection["phonemes"]!=donor["target_ipa"] or selection["alphabet"]!="ipa"
               or entry["provider"]!="doubao" or (entry["model"],entry["voice"])!=(donor["model"],donor["voice"])
               or "repair_provenance" in entry or entry["spoken_text"]!=u["spoken_text"]):
                raise ValueError(f"{uid}: source voice, selected pronunciation or script differs")
            path=(stage/entry["audio_path"]).resolve()
            if not path.is_relative_to(stage.resolve()):
                raise ValueError("Source audio outside project")
            original=samples(path)
            if sha(path.read_bytes())!=entry["audio_sha256"] or sha(original.tobytes())!=entry["pcm_sha256"]:
                raise ValueError("Changed source audio")
            origin=windows.get(entry["pcm_sha256"])
            if not origin or origin["cue"]!=uid:
                raise ValueError(f"{uid}: source PCM needs its own calibrated word windows")
            if [o["spoken_span"] for o in origin["occurrences"]]!=[[m["start"],m["end"]] for m in phi]:
                raise ValueError(f"{uid}: retrieval and calibrated source spans differ")
            repaired,events,edits=patch_pcm(original,syllable,entry["events"],origin["occurrences"])
            folder=stage/"narration/repairs"/uid
            folder.mkdir()
            fixed=folder/"speech.wav"
            write_wave(fixed,repaired)
            proven=dict(source_request_hash=entry["request_hash"],source_audio_sha256=entry["audio_sha256"],
                        source_audio_path=entry["audio_path"],source_pcm_sha256=entry["pcm_sha256"],
                        donor_pcm_sha256=donor["syllable_sha256"],donor_model=donor["model"],donor_voice=donor["voice"],
                        donor_record_path=str((library/donor_file.name).relative_to(stage).as_posix()),
                        target_ipa=selection["phonemes"],edits=edits,edge_method=origin["method"],
                        method="same_voice_english_syllable_splice",human_listening="pending")
            u["reading_rag"]=query["reading_rag"]
            entry.update(measure(fixed,events,u["spoken_text"]))
            entry.update(audio_path=fixed.relative_to(stage).as_posix(),events=events,
                events_sha256=canonical(events),cache_key=canonical([proven,entry["pcm_sha256"]]),cache_hit=False,
                reading_evidence=trace,reading_hash=reading_hash(u,"doubao",trace),repair_provenance=proven,
                pronunciation_strategy="same_voice_english_syllable_splice",audio_anchor_source="measured_splice_and_provider",
                alignment_status="provider_events_and_measured_repair",human_listening="pending")
            record=folder/"entry.json"
            save(record,entry)
            u["selected_same_voice_repair"]=dict(record_path=record.relative_to(stage).as_posix(),record_sha256=sha(record.read_bytes()))
            entry["selected_repair_record_sha256"]=u["selected_same_voice_repair"]["record_sha256"]
            audit.append(dict(cue=uid,source_samples=len(original),output_samples=len(repaired),
                              edits=edits,selected_reading=selection["record_id"]))
        if not audit:
            raise ValueError("No selected phi occurrences")
        save(stage/"narration/plan.json",plan)
        save(stage/"narration/audio_bundle.json",bundle)
        save(stage/"narration/repairs/applied.json",dict(donor=donor,affected_cues=audit,human_listening="pending"))
        stage.rename(output)
    print("Affected cues",len(audit),"syllables",sum(len(c["edits"]) for c in audit))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path)
    p.add_argument("donor",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--windows",type=Path,default=Path(__file__).with_name("phi_source_windows.json"))
    a=p.parse_args()
    derive(a.source,a.donor,a.output,a.windows)
