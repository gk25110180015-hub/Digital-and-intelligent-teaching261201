"""Migrate a reviewed Doubao lesson into a separate, whole-sentence SSML edition."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import xml.etree.ElementTree as ET

from handwriting_board.greek_ipa import iter_greek, resolve_greek
from handwriting_board.narration_audio import SR, content_hash, read_wave
from handwriting_board.native_sentence import provider_text_check
from handwriting_board.reading_retrieval import (
    GREEK_CMU_PHI_PROFILE, GREEK_GLYPH_SSML_PROFILE, GREEK_SSML_PROFILE, enable_reading_retrieval,
)


def read(path):
    return json.loads(path.read_bytes())


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", encoding="utf8")


def prepare(previous, output):
    previous, output = previous.resolve(), output.resolve()
    if output.exists() or previous.is_relative_to(output) or output.is_relative_to(previous):
        raise ValueError("Select a new, independent destination")
    plan = read(previous/"narration/plan.json")
    old = read(previous/"narration/audio_bundle.json")
    if old["provider_mode"] != "doubao" or plan["board_revision"] != old["board_revision"]:
        raise ValueError("Expected a previously synthesized Doubao project")
    plan["default_provider"] = "doubao"
    targets = [u for u in plan["utterances"] if any(iter_greek(u["spoken_text"]))]
    if not targets:
        raise ValueError("No Greek letter readings in the reviewed script")
    for u in targets:
        u.pop("selected_same_voice_repair",None)
    enable_reading_retrieval(targets)
    if any(not u.get("doubao_greek_ssml") for u in targets):
        raise ValueError("A Greek cue was not marked for native synthesis")
    keep_other_repairs = any("selected_same_voice_repair" in u for u in plan["utterances"])
    output.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp)/"project"
        # Keep the immutable input and the content-addressed native sentence cache.
        # The new bundle and both media clocks are built from the fresh plan.
        ignored = ["qa","preview","video","logs","timeline-*.json","final","audio_bundle.json"]
        if not keep_other_repairs:
            ignored.append("repairs")
        shutil.copytree(previous,stage,ignore=shutil.ignore_patterns(*ignored))
        save(stage/"narration/plan.json",plan)
        stage.rename(output)
    print("SSML target cues:", ", ".join(u["id"] for u in targets), flush=True)


def inspect_markup(text, terms, body, uid, profile=GREEK_SSML_PROFILE):
    if "text" in body or not body.get("ssml"):
        raise ValueError("Invalid whole-sentence SSML payload in "+uid)
    xml = ET.fromstring(body["ssml"])
    if xml.tag != "speak":
        raise ValueError("Expected a complete SSML document in "+uid)
    expected = []
    start = 0
    offset = 0
    expected_tags = []
    for term in terms:
        prefix = text[start:term["start"]]
        surface = term["glyph"] if profile == GREEK_GLYPH_SSML_PROFILE else term["name"]
        expected.extend((prefix,surface))
        offset += len(prefix)
        cmu_phi = profile == GREEK_CMU_PHI_PROFILE and term["name"] == "phi"
        expected_tags.append((offset,surface,"cmu" if cmu_phi else "ipa",
                              term["cmu"] if cmu_phi else term["ipa"]))
        offset += len(surface)
        start = term["end"]
    expected.append(text[start:])
    if "".join(xml.itertext()) != "".join(expected):
        raise ValueError("SSML changed the script outside selected Greek names in "+uid)
    annotations, actual_tags = [], []
    offset = len(xml.text or "")
    for node in xml:
        if len(node) or node.tag not in {"phoneme","sub"}:
            raise ValueError("Unexpected SSML element in "+uid)
        surface = node.text or ""
        annotations.append(dict(tag=node.tag,surface=surface,**node.attrib))
        if node.tag == "phoneme" and resolve_greek(surface):
            actual_tags.append((offset,surface,node.get("alphabet"),node.get("ph")))
        offset += len(surface) + len(node.tail or "")
    if actual_tags != expected_tags:
        raise ValueError("Greek annotation count, position, surface or pronunciation differs in "+uid)
    return annotations


def verify(previous, project, dest):
    prior = read(previous/"narration/audio_bundle.json")
    bundle = read(project/"narration/audio_bundle.json")
    plan = read(project/"narration/plan.json")
    old_plan = read(previous/"narration/plan.json")
    units = {u["id"]:u for u in plan["utterances"]}
    before = {a["utterance_id"]:a for a in prior["utterances"]}
    after = {a["utterance_id"]:a for a in bundle["utterances"]}
    order = [u["id"] for u in old_plan["utterances"]]
    if (len(set(order)) != len(order) or order != [u["id"] for u in plan["utterances"]] or
            order != [e["utterance_id"] for e in prior["utterances"]] or
            order != [e["utterance_id"] for e in bundle["utterances"]]):
        raise ValueError("The edition does not cover the same lesson")
    if (prior["provider_mode"] != "doubao" or bundle["provider_mode"] != "doubao" or
            len({p["board_revision"] for p in (old_plan,plan,prior,bundle)}) != 1):
        raise ValueError("The edition changed provider or board revision")
    def board_files(root):
        return {p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
                for p in (root/"ir").rglob("*.json")}
    ir_hashes = board_files(previous)
    if board_files(project) != ir_hashes:
        raise ValueError("The edition changed board IR")
    report = dict(sample_rate=SR,provider="doubao",model=before[order[0]]["model"] if order else None,
                  board_ir_sha256=ir_hashes,unchanged_cues=[],
                  native_sentences=[],human_listening="pending")
    for old_unit in old_plan["utterances"]:
        uid = old_unit["id"]
        u = units[uid]
        a, old = after[uid], before[uid]
        if ((u["spoken_text"],u["tts_text"]) != (old_unit["spoken_text"],old_unit["tts_text"]) or
                (u["spoken_text"],u["tts_text"]) != (a["spoken_text"],a["tts_text"])):
            raise ValueError("The original teaching script changed in "+uid)
        if (a["spoken_text"],a["voice"],a["rate"],a["model"]) != (old["spoken_text"],old["voice"],old["rate"],old["model"]):
            raise ValueError("Unexpected script or speaker change in "+uid)
        surface_key = "glyph" if u.get("doubao_greek_ssml") == GREEK_GLYPH_SSML_PROFILE else "name"
        terms = [dict(term,ssml_surface=term[surface_key]) for term in iter_greek(old_unit["spoken_text"])]
        if bool(terms) != bool(u.get("doubao_greek_ssml")):
            raise ValueError("Greek cue selection mismatch in "+uid)
        if not terms:
            pcm = read_wave(project/a["audio_path"])
            old_pcm = read_wave(previous/old["audio_path"])
            digest = hashlib.sha256(pcm).hexdigest()
            if pcm != old_pcm or digest != a["pcm_sha256"] or digest != old["pcm_sha256"]:
                raise ValueError("Unexpected change to unrelated audio in "+uid)
            report["unchanged_cues"].append(uid)
            continue
        if "selected_same_voice_repair" in u or "repair_provenance" in a or "selected_repair_record_sha256" in a:
            raise ValueError("Local audio repair selected in "+uid)
        cached = read(project/"narration/audio-cache/native"/(a["request_hash"]+".json"))
        identity = cached["identity"]
        body = identity["request"]["body"]
        if (content_hash(identity) != a["request_hash"] or identity["provider"] != "doubao" or
                body["model_id"] != identity["model"] or body["model_id"] != a["model"]):
            raise ValueError("Invalid cached provider request in "+uid)
        profile = u["doubao_greek_ssml"]
        tags = inspect_markup(old_unit["spoken_text"], terms, body, uid, profile)
        evidence = a["greek_ssml_evidence"]
        if (evidence["profile"] != profile or evidence["query_spans"] != terms or
                evidence["selected_evidence_sha256"] != identity["greek_ssml_evidence_sha256"]):
            raise ValueError("Greek request evidence differs from the source spans in "+uid)
        pcm = read_wave(project/a["audio_path"])
        raw = (project/a["raw_audio_path"]).read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if (pcm != raw or digest != a["pcm_sha256"] or digest != a["raw_sha256"] or
                digest != cached["raw_sha256"] or digest != cached["metrics"]["pcm_sha256"] or
                len(pcm) != 2*a["sample_count"] or a["sample_rate"] != SR):
            raise ValueError("Published audio differs from the provider's whole-sentence response in "+uid)
        response = cached["provider_metadata"]
        if (content_hash(response) != cached["metadata_sha256"] or response["original_format"] != "s16le" or
                response["original_sample_rate"] != SR):
            raise ValueError("Invalid original response metadata in "+uid)
        segments = response.get("alignment_segments") or []
        returned = "".join(seg.get("text","") for seg in segments)
        if not returned or returned != response.get("provider_normalized_text"):
            raise ValueError("Missing complete provider transcript in "+uid)
        check = provider_text_check(old_unit["spoken_text"], a["submitted_controls"], response)
        if check["status"] != "matched" or check != a["provider_text_check"]:
            raise ValueError("Provider transcript differs from the source script in "+uid)
        report["native_sentences"].append(dict(cue=uid,profile=profile,spoken_text=u["spoken_text"],ssml=body["ssml"],annotations=tags,
            greek_occurrences=terms,annotation_count=len(terms),provider_returned_text=returned,
            provider_alignment_segments=segments,raw_pcm_sha256=digest,
            voice=a["voice"],model=a["model"],rate=a["rate"],request_hash=a["request_hash"],pcm_sha256=digest,
            old_duration_s=old["sample_count"]/SR,new_duration_s=len(pcm)/(2*SR),provider_text_check=a["provider_text_check"],
            alignment_status=a["alignment_status"],mappings=a["pronunciation_mappings"]))
    if not report["native_sentences"]:
        raise ValueError("No Greek sentences were verified")
    if "reused_native_receipts_sha256" in plan or (project/"narration/cmu-native-receipts").exists():
        from examples.m1.reuse_native_receipts import verify_import
        report["archived_receipts"] = verify_import(project,previous,plan.get("reused_native_receipts_sha256"),
                                                    report["native_sentences"])
    dest.parent.mkdir(exist_ok=True,parents=True)
    save(dest,report)
    print("Verified full-response PCM:", len(report["native_sentences"]), "unchanged cues:",len(report["unchanged_cues"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode",required=True)
    for name in ("prepare","verify"):
        p = sub.add_parser(name)
        p.add_argument("previous",type=Path)
        p.add_argument("project",type=Path)
        if name == "verify":
            p.add_argument("report",type=Path)
    a = parser.parse_args()
    if a.mode == "prepare":
        prepare(a.previous,a.project)
    else:
        verify(a.previous,a.project,a.report)
