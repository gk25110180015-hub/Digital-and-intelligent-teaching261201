"""Spot-check final MP4 pixels for spoken brackets, phi bounds and the final fraction.

PYTHONPATH=. python examples/m1/check_semantic_frames.py PROJECT OUTPUT.json
"""
import argparse
import json
import math
from pathlib import Path
import numpy as np
from handwriting_board.phasec_audit import reference, ink
from handwriting_board.qa import decode
from handwriting_board.render import read_project, frame_size
from handwriting_board.render_page import PageFrame
from examples.m1.audit_teaching_sync import onset, read


def inspect(project):
    root,cfg,pages=read_project(project)
    timeline=read(root/"narration/timeline-final.json")
    plan=read(root/"narration/plan.json")
    authored={r["id"]:r for r in plan["utterances"]}
    page_objects={p["page_id"]:p for p in pages}
    fps,sr=timeline["fps"],timeline["sample_rate"]
    size=frame_size("final")
    verified=[]
    for group in timeline["groups"]:
        clip=root/"video"/group["filename"]
        cues={u["utterance_id"]:u for u in group["utterances"]}
        for sheet in group["pages"]:
            page=page_objects[sheet["page_id"]]
            blank=PageFrame(page,root,size,cfg["settings"]).blank
            sources={(el["id"],s["id"]):s for el in page["elements"] for s in el["strokes"]}
            strokes=sheet["strokes"]
            def measured_ink(frame):
                return ink(decode(clip,frame,fps,size),blank)
            def mask(rows):
                return reference([sources[r["element_id"],r["stroke_id"]] for r in rows],page,size)>90
            for uid,u in authored.items():
                if uid not in cues or u["page_id"]!=sheet["page_id"]:
                    continue
                cue=cues[uid]
                begin=cue["audio_sample_start"]/sr
                refs=u.get("visible_refs",[])
                if uid=="p1_10" and "board_steps" not in u:
                    refs=[{"element_id":"e009","object_id":"e009/12/left"}]
                if refs and "方括号" in u["spoken_text"]:
                    pos=u["spoken_text"].index("方括号")
                    local=onset(cue["events"],[pos,pos+3])
                    t=begin+(local or 0)
                    frame=math.ceil(t*fps)
                    bitmap=measured_ink(frame)
                    coverage=[]
                    for ref in refs:
                        rows=[r for r in strokes if r["element_id"]==ref["element_id"] and r["object_id"]==ref["object_id"]]
                        area=mask(rows)
                        coverage.append(dict(**ref,reference_pixels=int(area.sum()),
                                             covered_fraction=round(float(bitmap[area].mean()),4)))
                    verified.append(dict(cue=uid, text="方括号",audio_s=t if local is not None else None,
                                         sampled_s=frame/fps, probe="provider_word" if local is not None else "cue_start",
                                         object_coverage=coverage, all_visible=all(r["covered_fraction"]>=.8 for r in coverage)))
                if "board_steps" not in u:
                    continue
                for step in u["board_steps"]:
                    if step["anchor_text"] not in ("phi 一","phi 二","十五分之五十二"):
                        continue
                    bind=u["bindings"][step["binding_indices"][0]]
                    row=next(r for r in strokes if r["element_id"]==bind["element_id"] and r["stroke_id"]==bind["stroke_ids"][0])
                    at=row["start_frame"]
                    area=mask([row])
                    before=measured_ink(at-1)
                    clear=area & ~before
                    threshold=max(2,math.ceil(.03*int(area.sum())))
                    seen=None
                    for frame in range(at,row["end_frame"]+1):
                        if np.count_nonzero(measured_ink(frame)&clear)>=threshold:
                            seen=frame
                            break
                    local=onset(cue["events"],step["spoken_span"])
                    measured=next((e for e in cue["events"] if e.get("spoken_span",[None])[0]==step["spoken_span"][0]),{})
                    speech=begin+local if local is not None else None
                    verified.append(dict(cue=uid,text=step["anchor_text"], object_id=row["object_id"],
                                    reference_pixels=int(area.sum()), visible_ink_threshold=threshold,
                                    prior_frame_ink_pixels=int((area&before).sum()),
                                    scheduled_frame=at, first_new_ink_frame=seen, audio_s=speech,
                                    audio_onset_source=measured.get("timing_source","provider_span") if speech is not None else None,
                                    observed_offset_ms=round(1000*(seen/fps-speech),2)
                                       if seen is not None and speech is not None else None))
    return {"method":"Decode RGB frames of final H.264. Measure ink at original vector-object mask. "
                     "Pure observation sampled at mapped word onset, or cue start for a provider without word timing. "
                     "Moving target requires newly visible ink against its previous frame.",
            "checks":verified}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    report=inspect(args.project)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(json.dumps(report,ensure_ascii=True))
