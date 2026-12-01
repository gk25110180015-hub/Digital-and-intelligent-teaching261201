"""Schedule contiguous pen groups against authored speech spans on the PCM clock."""
import math


def measured_onset(events, span):
    # A word/alias covering the onset only provides its own boundary. Never
    # interpolate a character time inside a provider word.
    for event in events:
        lo_hi = event.get("spoken_span")
        if lo_hi and lo_hi[0] == span[0] and lo_hi[1] > span[0]:
            return event["start_s"]
    return None


def onset_evidence(events, span):
    event=next((e for e in events if e.get("spoken_span",[None])[0]==span[0]),None)
    return event.get("timing_source","provider_span") if event else "phrase_estimate"


def validate_steps(utterance):
    text = utterance["spoken_text"]
    steps = utterance["board_steps"]
    covered = []
    previous = 0
    for step in steps:
        lo, hi = step["spoken_span"]
        indices = step["binding_indices"]
        if not (0 <= previous <= lo < hi <= len(text) and step["anchor_text"] == text[lo:hi]):
            raise ValueError(f"{utterance['id']}: stale or unordered semantic speech span {step}")
        if not indices or not all(type(n) is int for n in indices):
            raise ValueError(f"{utterance['id']}: invalid binding indices")
        previous = hi
        covered.extend(indices)
    if covered != list(range(len(utterance["bindings"]))):
        raise ValueError(f"{utterance['id']}: semantic steps must cover each binding in order, exactly once")
    if utterance.get("visual_policy") == "observe" and covered:
        raise ValueError(f"{utterance['id']}: observation cannot write new objects")
    return steps


def step_records(utterance, audio, static, moving, page_start, start, fps, allocate):
    steps = validate_steps(utterance)
    sr = audio["sample_rate"]
    duration = audio["sample_count"]/sr
    text = utterance["spoken_text"]
    first = audio["events"][0]["start_s"] if audio["events"] else 0
    last = audio["events"][-1]["end_s"] if audio["events"] else duration
    to_frame = lambda seconds: math.ceil((start + round(sr*seconds))*fps/sr)
    pen_groups = [[] for _ in steps]
    index = {id(utterance["bindings"][n]): i for i,step in enumerate(steps) for n in step["binding_indices"]}
    for stroke in moving:
        pen_groups[index[id(stroke[2])]].append(stroke)
    active = []
    for i, (step, strokes) in enumerate(zip(steps, pen_groups)):
        if not strokes:
            continue
        lo, hi = step["spoken_span"]
        onset = measured_onset(audio["events"], (lo, hi))
        if onset is None:
            # Estimate within real adjacent provider boundaries when available,
            # else inside the measured PCM. Keep this out of word-level QA.
            before_char, after_char = 0, len(text)
            before_t, after_t = first, last
            for event in audio["events"]:
                span = event.get("spoken_span")
                if span and span[1] <= lo:
                    before_char, before_t = span[1], event["end_s"]
                if span and span[0] >= lo:
                    after_char, after_t = span[0], event["start_s"]
                    break
            relative = (lo-before_char)/max(1, after_char-before_char)
            sec = before_t + relative*max(0, after_t-before_t)
        else:
            sec = onset
        active.append((i, step, strokes, onset, sec, to_frame(sec)))
    cursor = page_start
    records = list(static)
    for j,(i,step,strokes,onset,seconds,target) in enumerate(active):
        cursor = max(cursor, target)
        stop = active[j+1][-1] if j+1 < len(active) else to_frame(last)
        available = max(0, stop-cursor)
        counts = allocate([budget for _,budget,_ in strokes], available, False)
        compressed = sum(counts) > available
        if compressed:
            # Ordinary gesture budgets can force the following clause several
            # words late in dense Chinese text. Preserve two visible frames per
            # stroke, sharing any remaining frames by the original stroke length.
            target_sum = max(2*len(counts), available)
            slack = [n-2 for n in counts]
            if target_sum == 2*len(counts):
                counts = [2]*len(counts)
            else:
                shares = [(target_sum-2*len(counts))*s/sum(slack) for s in slack]
                counts = [2+math.floor(x) for x in shares]
                order = sorted(range(len(counts)), key=lambda k: -(shares[k] % 1))
                for k in order[:target_sum-sum(counts)]:
                    counts[k] += 1
        for k,((record,budget,_),count) in enumerate(zip(strokes,counts)):
            record.update(start_frame=cursor, end_frame=cursor+count, baseline_frames=budget,
                          stroke_schedule_method="bounded_phasec_frame_budgets", semantic_step_index=i,
                          compressed_for_semantic_window=compressed,
                          timing_source="semantic_step_window" if onset is not None else "phrase_estimate",
                          lead_ms=0)
            if k==0:
                record.update(semantic_anchor_text=step["anchor_text"], semantic_span=step["spoken_span"],
                              semantic_target_local_s=seconds, anchor_adjustment_frames=cursor-target,
                              anchor_measurement=onset_evidence(audio["events"],step["spoken_span"]))
            records.append(record)
            cursor += count
    for r in records:
        r["stroke_start_s"] = r["start_frame"]/fps
        r["stroke_end_s"] = r["end_frame"]/fps
    return records, cursor


def check_observation(utterance, items, completed, page_start, start, sr, fps):
    if utterance.get("visual_policy") != "observe":
        return
    if utterance["bindings"]:
        raise ValueError(f"{utterance['id']}: observation must hold the pen")
    for ref in utterance.get("visible_refs", []):
        target = (ref["element_id"], ref["object_id"])
        relevant = [(k,e) for k,(e,s,_) in items.items() if (k[0],s["object_id"]) == target]
        if not relevant:
            raise ValueError(f"{utterance['id']}: unknown observed object {target}")
        for key, el in relevant:
            ready = page_start if el.get("style",{}).get("display_on_entry") else completed.get(key)
            if ready is None or ready*sr > start*fps:
                raise ValueError(f"{utterance['id']}: observed object is not fully visible {target}")
