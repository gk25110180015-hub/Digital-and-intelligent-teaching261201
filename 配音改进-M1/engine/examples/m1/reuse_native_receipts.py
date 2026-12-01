"""Build a separate CMU phi edition using four archived, complete Doubao responses."""
import argparse
import hashlib
from pathlib import Path
import shutil
import tempfile

from handwriting_board import native_sentence
from handwriting_board.narration_audio import SR, content_hash, measure, read_wave
from handwriting_board.providers import doubao
from handwriting_board.reading_retrieval import GREEK_CMU_PHI_PROFILE
from examples.m1.native_greek_edition import inspect_markup, prepare, read, save


# Canonical JSON digests of the four archived HTTP receipts, including their
# provider request/log IDs, actual submitted JSON, alignment and raw PCM hash.
RECEIPTS = {
    "p1_07":"c532792faede49426b2e03b170159ffe57adcbcbb023f5ca48937b749b3e1a5d",
    "p1_09":"778d5af4b11fe9e5829d2751b86dfb4fd78ed3d7a0ad46d1cb4483d43da39893",
    "p1_13":"97c128a512083798c1a5f3dc60a26f809ee87a07c70d7e6941256d443e53ca9f",
    "p1_16":"12aa2a9957e13f48cddf077e46a0d69d139948428aab6b60d51549f8e18a9001",
}


def digest(value):
    return hashlib.sha256(value).hexdigest()


def import_one(unit, old, receipts, cache, evidence):
    uid = unit["id"]
    path = receipts/(uid+".json")
    original = read(path)
    if content_hash(original) != RECEIPTS[uid]:
        raise ValueError("Unrecognized or modified original receipt "+uid)
    req,voice,rules = native_sentence.compile_request(unit,"doubao",old["voice"],old["rate"])
    identity = native_sentence.request_identity(req,"doubao")
    if (uid != original["cue_id"] or original["status"] != "audio_received" or original["http_status"] != 200 or
            original["expected_transcript"] != unit["spoken_text"] or original["voice"] != voice or
            original["model"] != old["model"] or original["model"] != doubao.MODEL or
            identity["request"] != dict(url=original["endpoint"],body=original["payload"])):
        raise ValueError("Compiled request or source script differs from archived network request "+uid)
    trace = req["greek_ssml_evidence"]
    inspect_markup(unit["spoken_text"],trace["query_spans"],req["body"],uid,GREEK_CMU_PHI_PROFILE)
    wav = receipts/(uid+".wav")
    data = read_wave(wav)
    if digest(data) != original["sha256_pcm"] or len(data) != original["samples"]*2:
        raise ValueError("Original response PCM mismatch "+uid)
    # Convert the archived streaming words exactly as the live Doubao decoder
    # does, while retaining the service's original word-level JSON separately.
    segments = [{k:event[k] for k in ("text","words","phonemes") if k in event}
                for event in original["alignment_events"]]
    words = [dict(text=w["word"],start_ms=round(1000*w["startTime"]),end_ms=round(1000*w["endTime"]),
                  source="provider") for segment in segments for w in segment["words"]]
    transcript = "".join(e["text"] for e in segments)
    metadata = dict(original_sample_rate=SR,original_format="s16le",alignment_events=words,
                    alignment_segments=segments,provider_normalized_text=transcript)
    check = native_sentence.provider_text_check(unit["spoken_text"],rules,metadata)
    events,status = native_sentence.mapped_events(unit["spoken_text"],rules,metadata,len(data)/(2*SR))
    if (transcript != original["provider_transcript"] or check["status"] != "matched" or
            status != "provider_events" or not events):
        raise ValueError("Original service text or word intervals failed the current alignment check "+uid)
    for window in original["phi_windows"]:
        match = next(e for e in events if e["spoken_span"]==window["spoken_span"])
        if [round(match[k]*SR) for k in ("start_s","end_s")] != [window["start_sample"],window["end_sample"]]:
            raise ValueError("Reported phi window differs from raw network alignment "+uid)
    metrics = measure(wav,events,unit["spoken_text"])
    key = content_hash(identity)
    proof = dict(cue=uid,request_hash=key,archived_receipt=uid+".json",receipt_json_sha256=RECEIPTS[uid],
                 receipt_file_sha256=digest(path.read_bytes()),request_id=original["request_id"],
                 provider_log_id=original["provider_log_id"],original_source_plan_sha256=original["source_plan_sha256"],
                 raw_pcm_sha256=digest(data),wav_sha256=metrics["audio_sha256"],samples=metrics["sample_count"],
                 native_metadata_sha256=content_hash(metadata))
    dest = cache/(key+".json")
    if dest.exists():
        existing = read(dest)
        if existing["identity"] != identity:
            raise ValueError("Unexpected request identity collision "+uid)
        if existing["raw_sha256"] != proof["raw_pcm_sha256"]:
            shutil.copy2(dest,evidence/(uid+"-previous-cache-record.json"))
    shutil.copyfile(path,evidence/proof["archived_receipt"])
    # Reuse the complete original WAV container and preserve all 16-bit samples.
    shutil.copyfile(wav,cache/(metrics["audio_sha256"]+".wav"))
    (cache/(proof["raw_pcm_sha256"]+".original")).write_bytes(data)
    record = dict(identity=identity,metrics=metrics,provider_metadata=metadata,raw_sha256=digest(data),
                  metadata_sha256=content_hash(metadata),events=events,events_sha256=content_hash(events),
                  alignment_status=status,imported_receipt=proof)
    save(dest,record)
    return proof


def verify_import(project, previous, marker, sentences):
    """Link every published sentence back to its unmodified archived network receipt."""
    evidence = project/"narration/cmu-native-receipts"
    manifest = read(evidence/"manifest.json")
    expected_source = digest((previous/"narration/plan.json").read_bytes())
    if content_hash(manifest) != marker or manifest["source_project_plan_sha256"] != expected_source:
        raise ValueError("Archived receipt manifest or source plan changed")
    published = {s["cue"]:s for s in sentences}
    proofs = {s["cue"]:s for s in manifest["sentences"]}
    if set(proofs) != set(RECEIPTS) or len(manifest["sentences"]) != len(RECEIPTS) or set(published) != set(RECEIPTS):
        raise ValueError("Published receipt set differs from the four archived cues")
    for uid,proof in proofs.items():
        receipt_file = evidence/(uid+".json")
        original = read(receipt_file)
        row = published[uid]
        cached = read(project/"narration/audio-cache/native"/(row["request_hash"]+".json"))
        if (proof["archived_receipt"] != uid+".json" or
                content_hash(original) != RECEIPTS[uid] or proof["receipt_json_sha256"] != RECEIPTS[uid] or
                digest(receipt_file.read_bytes()) != proof["receipt_file_sha256"] or
                row["profile"] != GREEK_CMU_PHI_PROFILE or cached.get("imported_receipt") != proof or
                cached["identity"]["request"] != dict(url=original["endpoint"],body=original["payload"]) or
                row["request_hash"] != proof["request_hash"] or row["pcm_sha256"] != original["sha256_pcm"] or
                cached["metadata_sha256"] != proof["native_metadata_sha256"]):
            raise ValueError("Published recording differs from the selected archived receipt "+uid)
    return manifest


def migrate(previous, receipts, output):
    previous,receipts,output = [p.resolve() for p in (previous,receipts,output)]
    if output.exists() or any(p.is_relative_to(output) or output.is_relative_to(p) for p in (previous,receipts)):
        raise ValueError("Use a new project destination outside the source project and the archive")
    before = {u["utterance_id"]:u for u in read(previous/"narration/audio_bundle.json")["utterances"]}
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp)/"edition"
        prepare(previous,stage)
        plan_file = stage/"narration/plan.json"
        plan = read(plan_file)
        wanted = {u["id"]:u for u in plan["utterances"] if u.get("doubao_greek_ssml")}
        if set(wanted) != set(RECEIPTS):
            raise ValueError("Expected exactly the four archived mathematical cues")
        cache = stage/"narration/audio-cache/native"
        cache.mkdir(parents=True,exist_ok=True)
        evidence = stage/"narration/cmu-native-receipts"
        evidence.mkdir()
        proof = []
        for uid,unit in wanted.items():
            unit["doubao_greek_ssml"] = GREEK_CMU_PHI_PROFILE
            proof.append(import_one(unit,before[uid],receipts,cache,evidence))
        manifest = dict(profile=GREEK_CMU_PHI_PROFILE,
             source_project_plan_sha256=digest((previous/"narration/plan.json").read_bytes()),
             source="four archived Doubao HTTP whole-sentence responses",network_calls=0,sentences=proof)
        save(evidence/"manifest.json",manifest)
        plan["reused_native_receipts_sha256"] = content_hash(manifest)
        save(plan_file,plan)
        stage.rename(output)
    print("Imported four verified complete native responses in",output)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for k in ("previous","receipts","output"):
        p.add_argument(k,type=Path)
    args = p.parse_args()
    migrate(args.previous,args.receipts,args.output)
