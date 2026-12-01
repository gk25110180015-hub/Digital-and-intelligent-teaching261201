"""Derive a context-matched edition from a project with a selected same-voice /faɪ/ repair."""
import argparse
import copy
from pathlib import Path
import shutil
import tempfile

import numpy as np

from examples.m1.extract_phi_donors import read, samples, save, sha, write_wave
from handwriting_board.contextual_syllable import adapt_syllable
from handwriting_board.native_sentence import check_published_reading
from handwriting_board.narration_audio import SR, content_hash, measure


def project_file(root, rel):
    path = (root/rel).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"Invalid project asset {rel!r}")
    return path


def patch_sentence(root, row, unit, match_vowel):
    proof = row["repair_provenance"]
    if proof["method"] != "same_voice_english_syllable_splice" or proof["target_ipa"] != "faɪ":
        raise ValueError("Select a previously auditioned /faɪ/ syllable repair")
    selected = unit["selected_same_voice_repair"]
    previous_record = project_file(root, selected["record_path"])
    if sha(previous_record.read_bytes()) != selected["record_sha256"]:
        raise ValueError("The selected repair record has changed")
    original = samples(project_file(root, proof["source_audio_path"]))
    previous = samples(project_file(root, row["audio_path"]))
    donor_record = project_file(root, proof["donor_record_path"])
    donor_spec = read(donor_record)
    donor = samples(project_file(root, str(donor_record.with_suffix(".wav").relative_to(root))))
    if (sha(original.tobytes()) != proof["source_pcm_sha256"] or sha(previous.tobytes()) != row["pcm_sha256"]
            or sha(donor.tobytes()) != proof["donor_pcm_sha256"] or donor_spec["voice"] != row["voice"]
            or donor_spec["model"] != row["model"] or donor_spec["target_ipa"] != proof["target_ipa"]):
        raise ValueError("The previous repair or its source voice has changed")
    result = previous.copy()
    events = copy.deepcopy(row["events"])
    updated = []
    last_hi = 0
    for edit in proof["edits"]:
        lo, hi = edit["output_window_samples"]
        a, b = edit["source_window_samples"]
        if not (last_hi <= lo < hi <= len(previous) and 0 <= a < b <= len(original) and hi-lo == b-a):
            raise ValueError("Context matching requires a non-overlapping original calibration on the same clock")
        span = edit["spoken_span"]
        word, = [e for e in events if e.get("spoken_span") == span]
        if word["timing_source"] != "term_pcm_splice" or word["text"].lower() != "phi":
            raise ValueError("Cannot match the selected syllable to the transcript")
        context = round(.6*SR)
        sound, details = adapt_syllable(donor, previous[max(0,lo-context):lo], previous[hi:hi+context],
                                        original[a:b], sample_rate=SR)
        if match_vowel:
            from handwriting_board.contextual_colour import match_vowel_colour
            index = events.index(word)
            following = events[index+1:index+3]
            if (len(following) == 2 and following[0]["text"] in ("一","二") and following[1]["text"] == "在"):
                zai = following[1]
                start, stop = (round(zai[k]*SR) for k in ("start_s","end_s"))
                if not hi <= start < stop <= len(previous):
                    raise ValueError("Invalid same-sentence vowel reference")
                reference = previous[start:stop]
                sound, colour = match_vowel_colour(sound,reference,sample_rate=SR)
                details["vowel_reference"] = dict(text=zai["text"], spoken_span=zai["spoken_span"],
                    samples=[start,stop], pcm_sha256=sha(reference.tobytes()), analysis=colour)
            else:
                details["vowel_reference"] = None
        if sound.dtype != np.dtype("int16") or sound.shape != (hi-lo,) or not np.any(sound):
            raise ValueError("Adapted syllable must fill the calibrated PCM window")
        onset, end = details.get("onset_sample", 0), details.get("end_sample", len(sound))
        if not (0 <= onset < end <= len(sound)):
            raise ValueError("Invalid adapted syllable boundaries")
        mixed = sound.copy()
        # Four milliseconds at the cut boundaries connect to the existing waveform.
        nfade = min(96, len(mixed)//4)
        ramp = np.linspace(0, 1, nfade)
        mixed[:nfade] = np.rint(previous[lo:lo+nfade]*(1-ramp) + mixed[:nfade]*ramp)
        mixed[-nfade:] = np.rint(mixed[-nfade:]*(1-ramp) + previous[hi-nfade:hi]*ramp)
        result[lo:hi] = mixed
        word.update(start_s=(lo+onset)/SR, end_s=(lo+end)/SR)
        new_edit = dict(spoken_span=span, source_window_samples=[a,b], output_window_samples=[lo,hi],
                        actual_inserted_syllable_samples=[lo+onset,lo+end],
                        realized_pcm_sha256=sha(mixed[onset:end].tobytes()), context_match=details)
        updated.append(new_edit)
        last_hi = hi
    if not updated:
        raise ValueError("No calibrated syllables in the repair")
    dest = previous_record.parent/"context-matched"
    dest.mkdir()
    wav = dest/"speech.wav"
    write_wave(wav, result)
    latest = dict(proof, method="context_matched_approved_syllable", edits=updated,
                  previous_selection=selected.copy(), previous_pcm_sha256=row["pcm_sha256"],
                  source_pronunciation_verdict="user_confirmed", human_listening="pending")
    new_row = dict(row)
    new_row.pop("selected_repair_record_sha256",None)
    new_row.update(measure(wav,events,row["spoken_text"]))
    new_row.update(audio_path=wav.relative_to(root).as_posix(), repair_provenance=latest, events=events,
                   events_sha256=content_hash(events), cache_hit=False, pronunciation_strategy=latest["method"],
                   cache_key=content_hash([latest, new_row["pcm_sha256"]]))
    entry_file = dest/"entry.json"
    save(entry_file, new_row)
    digest = sha(entry_file.read_bytes())
    new_row["selected_repair_record_sha256"] = digest
    unit["selected_same_voice_repair"] = dict(record_path=entry_file.relative_to(root).as_posix(),record_sha256=digest)
    return new_row


def derive(source, dest, match_vowel=False):
    source, dest = source.resolve(), dest.resolve()
    if dest.exists() or dest.is_relative_to(source) or source.is_relative_to(dest):
        raise ValueError("Specify a new project outside the accepted project")
    dest.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".voice-context-") as tmp:
        stage = Path(tmp)/"project"
        shutil.copytree(source, stage, ignore=shutil.ignore_patterns("video","preview","logs","final","qa","timeline-*.json"))
        n = stage/"narration"
        plan, bundle = read(n/"plan.json"), read(n/"audio_bundle.json")
        if bundle["provider_mode"] != "doubao" or bundle["board_revision"] != plan["board_revision"]:
            raise ValueError("Mismatched Doubao synthesis project")
        units = {u["id"]:u for u in plan["utterances"]}
        previous_applied = n/"repairs/applied.json"
        applied = read(previous_applied)
        audit = []
        for i, row in enumerate(bundle["utterances"]):
            u = units[row["utterance_id"]]
            check_published_reading(u,row,"doubao")
            if "selected_same_voice_repair" in u and row["repair_provenance"]["target_ipa"] == "faɪ":
                updated = patch_sentence(stage, row, u, match_vowel)
                bundle["utterances"][i] = updated
                proof = updated["repair_provenance"]
                if proof["donor_pcm_sha256"] != applied["donor"]["syllable_sha256"]:
                    raise ValueError("Repair donor differs from the published selection")
                audit.append(dict(cue=u["id"], edits=proof["edits"], previous_pcm_sha256=row["pcm_sha256"],
                                  output_pcm_sha256=updated["pcm_sha256"], sample_count=updated["sample_count"]))
        if not audit:
            raise ValueError("No selected /faɪ/ repairs to adapt")
        save(n/"repairs/applied-before-context.json", applied)
        save(previous_applied, dict(donor=applied["donor"], affected_cues=audit,
             method="context_matched_approved_syllable", human_listening="pending"))
        save(n/"plan.json", plan)
        save(n/"audio_bundle.json", bundle)
        stage.rename(dest)
    return sum(len(c["edits"]) for c in audit)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("accepted_project", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--match-vowel-reference", action="store_true",
                        help="Fit the vowel colour using the aligned 在 after each subscript when available")
    args = parser.parse_args()
    print("Adapted occurrences", derive(args.accepted_project, args.output, args.match_vowel_reference))
