"""Recompute semantic timing from actual stroke frames, mapped speech events and PCM starts.

Pass --plan and --timeline from one build. Optionally add --prior-plan and
--prior-timeline for the delivered first edition. Outputs teacher-review points.
"""
import argparse
import json
import math
from pathlib import Path


# The prior teaching edition had no authored anchors. These are separately
# transcribed checkpoints. The index resolves to a specific original board
# object and its first/last stroke, even for repeated glyphs on the same line.
# A reference like “看方括号” requires the object to be completely visible.
OLD = {
    "p1_01": [(10, "二重积分"), (18, "定积分")],
    "p1_03": [(4, "积分区域"), (9, "不等式")],
    "p1_04": [(2, "y 积分"), (5, "x 积分")],
    "p1_05": [(10, "a 取到 b"), (16, "phi 下标一"), (24, "phi 下标二"), (35, "x 型区域")],
    "p1_09": [(10, "phi 下标一"), (21, "phi 下标二")],
    "p1_10": [(35, "看方括号", "visible"), (2, "y 积分"), (11, "a 走到 b")],
    "p1_14": [(19, "微分符号"), (21, "最里面的积分")],
    "p3_01": [(9, "x 加 y")],
    "p3_03": [(6, "y 等于 x 平方"), (11, "y 等于二 x")],
    "p3_04": [(4, "y 积分"), (7, "x 积分")],
    "p3_05": [(9, "x 平方等于二 x"), (19, "零和二")],
    "p3_06": [(15, "零到二"), (21, "x 平方取到二 x")],
    "p3_09": [(0, "把区域信息放回积分里"), (15, "x 加 y")],
    "p3_10": [(5, "x 乘 y"), (8, "y 平方的一半"), (15, "上限二 x"), (13, "下限 x 平方")],
    "p3_13": [(5, "四倍的 x 平方"), (9, "x 的三次方"), (21, "十五分之五十二")],
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def onset(events, span):
    for event in events:
        if event.get("spoken_span", [None])[0] == span[0]:
            return event["start_s"]
    return None


def describe(rows):
    measured = [r for r in rows if r.get("policy")=="write" and r["offset_ms"] is not None]
    absolute = sorted(abs(r["offset_ms"]) for r in measured)
    issues = sorted(measured, key=lambda r: -abs(r["offset_ms"]))
    return dict(write_points=len([r for r in rows if r["policy"]=="write"]),
                measured_write_points=len(measured), within_250ms=sum(v<=250 for v in absolute),
                p95_abs_offset_ms=absolute[math.ceil(.95*len(absolute))-1] if absolute else None,
                worst_abs_offset_ms=max(absolute, default=None),
                worst_write_points=[{k:r[k] for k in ("cue","text","object_id","offset_ms")}
                                    for r in issues[:3]])


def report(plan, timeline):
    if plan["board_revision"] != timeline["board_revision"]:
        raise ValueError("Timeline and plan revisions differ")
    fps, sr = timeline["fps"], timeline["sample_rate"]
    script = {u["id"]:u for u in plan["utterances"]}
    expected = [u["id"] for u in plan["utterances"]]
    if expected != [u["utterance_id"] for g in timeline["groups"] for u in g["utterances"]]:
        raise ValueError("Timeline and plan cue coverage or order differs")
    result = []
    for group in timeline["groups"]:
        for page in group["pages"]:
            rows, holds, tails = [], [], []
            strokes = page["strokes"]
            times = {(s["element_id"],s["stroke_id"]):s for s in strokes}
            if len(times)!=len(strokes):
                raise ValueError("Duplicate stroke identity")
            written = [(s["start_frame"],s["end_frame"]) for s in strokes if not s.get("display_on_entry")]
            if any(b-a < 2 for a,b in written) or any(b>c for (_,b),(c,_) in zip(written,written[1:])):
                raise ValueError("Pen order, overlap or minimum duration violated")
            prior_refs = []
            for t in group["utterances"]:
                if t["page_id"] != page["page_id"]:
                    continue
                uid, begin = t["utterance_id"], t["audio_sample_start"]/sr
                stop = begin + t["audio_sample_count"]/sr
                u = script[uid]
                if u["spoken_text"] != t["subtitle_text"]:
                    raise ValueError(f"Stale teaching text: {uid}")
                text, bindings = u["spoken_text"],u["bindings"]
                if "board_steps" in u:
                    checks = [(step["binding_indices"][0], step["spoken_span"], step["anchor_text"], "write")
                              for step in u["board_steps"]]
                else:
                    checks = []
                    for idx, phrase, *kind in OLD[uid]:
                        lo=text.index(phrase)
                        checks.append((idx,[lo,lo+len(phrase)],phrase,kind[0] if kind else "write"))
                for idx,span,phrase,policy in checks:
                    if text[slice(*span)]!=phrase:
                        raise ValueError(f"Stale checkpoint in {uid}: {phrase}")
                    binding = bindings[idx]
                    targets = [times[binding["element_id"], sid] for sid in binding["stroke_ids"]]
                    if not targets or any(s["utterance_id"]!=uid for s in targets):
                        raise ValueError(f"Missing or stale stroke window in {uid}")
                    onset_s = onset(t["events"],span)
                    event = next((e for e in t["events"] if e.get("spoken_span",[None])[0]==span[0]),{})
                    speech_s = None if onset_s is None else begin+onset_s
                    if all(s.get("display_on_entry") for s in targets):
                        policy = "visible"
                    frame = (max(s["end_frame"] for s in targets) if policy=="visible" else
                             min(s["start_frame"] for s in targets))
                    # Discrete movie frames start at frame/fps. Positive delta = pen late.
                    offset = None if speech_s is None else round(1000*(frame/fps-speech_s),2)
                    rows.append(dict(cue=uid, text=phrase, spoken_span=span, policy=policy,
                                    object_id=targets[0]["object_id"], element_id=binding["element_id"],
                                    board_frame=frame, board_s=round(frame/fps,4),
                                    speech_s=round(speech_s,4) if speech_s is not None else None,
                                    offset_ms=offset, timing=event.get("timing_source","provider_span") if onset_s is not None else "unmeasured"))
                if u.get("visual_policy") == "observe":
                    active = [s for s in strokes if not s.get("display_on_entry") and
                              s["end_frame"]/fps>begin and s["start_frame"]/fps<stop]
                    vis = []
                    mention = text.find("方括号")
                    spoken_at = onset(t["events"], [mention,mention+3]) if mention >= 0 else None
                    for ref in u.get("visible_refs",[]):
                        here = [s for s in strokes if (s["element_id"],s["object_id"]) ==
                                (ref["element_id"],ref["object_id"])]
                        if not here:
                            raise ValueError(f"Unknown observed object in {uid}: {ref}")
                        done = max(s["end_frame"] for s in here)/fps
                        vis.append(dict(**ref, visible_s=done, visible_at_cue_start=done<=begin))
                    holds.append(dict(cue=uid, cue_start_s=round(begin,4), duration_s=round(stop-begin,4),
                                      reference_phrase="方括号" if mention>=0 else None,
                                      actual_phrase_start_s=None if spoken_at is None else round(begin+spoken_at,4),
                                      pen_strokes=len(active), visible_refs=vis))
                    if active or any(not ref["visible_at_cue_start"] for ref in vis):
                        raise ValueError(f"Pen motion or invisible object during observation: {uid}")
                if t["writing_tail_samples"]>3*sr:
                    tails.append(dict(cue=uid, seconds=round(t["writing_tail_samples"]/sr,3)))
                prior_refs.extend((b["element_id"],s) for b in bindings for s in b["stroke_ids"])
            if prior_refs != list(times):
                raise ValueError("Timeline and script stroke order differ")
            result.append(dict(page=page["page_id"], fps=fps, strokes=len(strokes),
                               tallies=describe(rows), observation_holds=holds, writing_tail_over_3s=tails,
                               late_visibility=[r for r in rows if r["policy"]=="visible" and (r["offset_ms"] or 0)>0],
                               anchors=rows))
    return result


def compare_objects(old, new):
    result = []
    for prev, current in zip(old,new,strict=True):
        if prev["page"]!=current["page"] or prev["strokes"]!=current["strokes"]:
            raise ValueError("Different comparison page or stroke coverage")
        original = {r["object_id"]:r for r in prev["anchors"] if r["policy"]=="write"}
        paired = []
        for point in current["anchors"]:
            a=original.get(point["object_id"])
            if point["policy"]!="write" or not a:
                continue
            paired.append({"object_id":point["object_id"], "old_phrase":a["text"], "new_phrase":point["text"],
                           "old_offset_ms":a["offset_ms"], "new_offset_ms":point["offset_ms"]})
        distinct = {r["object_id"] for r in paired}
        if len(distinct)!=len(paired):
            raise ValueError("Ambiguous matched target")
        measured = [r for r in paired if None not in (r["old_offset_ms"],r["new_offset_ms"])]
        result.append(dict(page=current["page"], shared_targets=len(paired), jointly_measured=len(measured),
                           old_within_250ms=sum(abs(r["old_offset_ms"])<=250 for r in measured),
                           new_within_250ms=sum(abs(r["new_offset_ms"])<=250 for r in measured),
                           old_max_abs_ms=max((abs(r["old_offset_ms"]) for r in measured),default=None),
                           new_max_abs_ms=max((abs(r["new_offset_ms"]) for r in measured),default=None),
                           target_pairs=paired))
    return result


if __name__ == "__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    for name in ("plan","timeline","prior-plan","prior-timeline","output"):
        cli.add_argument("--"+name, type=Path, required=not name.startswith("prior-"))
    args=cli.parse_args()
    data={"method":"Signed first stroke onset (or final stroke for visibility) minus mapped vendor speech onset in ms. "
                   "Measured offsets use exact source-span start only. Estimates excluded. Each edition has its own "
                   "documented checkpoint set; distributions may cover different objects.",
          "current":report(read(args.plan),read(args.timeline))}
    if args.prior_plan or args.prior_timeline:
        if not args.prior_plan or not args.prior_timeline:
            cli.error("Both prior files are required")
        data["prior"]=report(read(args.prior_plan),read(args.prior_timeline))
        data["matched_board_objects"]=compare_objects(data["prior"],data["current"])
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    for edition,pages in data.items():
        if edition in ("current","prior"):
            for page in pages:
                print(edition,page["page"],json.dumps(page["tallies"],ensure_ascii=True))
