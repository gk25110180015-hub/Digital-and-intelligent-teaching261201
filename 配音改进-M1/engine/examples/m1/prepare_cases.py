"""Derive the two frozen M1 page excerpts from the approved four-page course."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import unicodedata

from handwriting_board.math_lexicon import apply_lexicon
from handwriting_board.reading_retrieval import enable_reading_retrieval
from handwriting_board.storage import read, save


def spoken_tokens(text):
    return "".join(c for c in text if not c.isspace() and not unicodedata.category(c).startswith("P"))


def prepare(source, output, groups):
    plan = read(source/"narration/plan.json")
    config = read(source/"project.yaml")
    pages = [read(source/p) for p in config["pages"]]
    expected = hashlib.sha256(json.dumps([config,pages],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    if expected != plan["board_revision"]:
        raise ValueError("Reviewed project revision mismatch")
    rows = {u["id"]: u for u in plan["utterances"]}
    utterances = []
    page_ids = []
    for group in groups:
        parts = [rows[k] for k in group["cue_ids"]]
        first = parts[0]
        pid = first["page_id"]
        if any(p["page_id"] != pid or p.get("needs_reading_review") for p in parts):
            raise ValueError("Group mixes pages or includes unreviewed content")
        if pid not in page_ids:
            page_ids.append(pid)
        text = group["text"]
        if spoken_tokens(text) != spoken_tokens("".join(p["spoken_text"] for p in parts)):
            raise ValueError("Frozen comparison script changed words in "+group["id"])
        bindings = deepcopy([b for p in parts for b in p["bindings"]])
        for binding in bindings:
            if binding.get("policy") == "word_anchor":
                raise ValueError("Rebind existing word anchors before merging")
            if binding.get("attach_to") in group["cue_ids"]:
                binding["attach_to"] = group["id"]
        sources = {e["element_id"]: e for p in parts for e in p["ir_sources"]}
        u = dict(id=group["id"], source_refs=group["cue_ids"], page_id=pid, source_file=first["source_file"],
                 source_text="\n".join(p["source_text"] for p in parts),
                 source_latex=first["source_latex"] if len(parts)==1 else None, ir_sources=list(sources.values()),
                 semantic_node_ids=list(dict.fromkeys(n for p in parts for n in p["semantic_node_ids"])),
                 spoken_text=text, tts_text=text, subtitle_text=text, pause_after_ms=parts[-1]["pause_after_ms"],
                 bindings=bindings, rule_version=first["rule_version"])
        utterances.append(u)
    covered = [k for g in groups for k in g["cue_ids"]]
    if covered != [u["id"] for u in plan["utterances"] if u["page_id"] in page_ids]:
        raise ValueError("Excerpt must cover each selected page in order")
    indices = [next(i for i,p in enumerate(pages) if p["page_id"]==pid) for pid in page_ids]
    config["pages"] = [config["pages"][i] for i in indices]
    config["groups"] = [dict(title=p,filename=p+".mp4",pages=[i]) for i,p in enumerate(page_ids)]
    selected = [pages[i] for i in indices]
    revision = hashlib.sha256(json.dumps([config,selected],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    version = apply_lexicon(utterances)
    enable_reading_retrieval(utterances)
    output.mkdir(parents=True,exist_ok=False)
    shutil.copytree(source/"input",output/"input")
    for path,page in zip(config["pages"],selected):
        save(output/path,page)
    save(output/"project.yaml",config)
    save(output/"narration/plan.json",dict(schema_version="1.0",mode="read_only",board_revision=revision,
         reading_profile=plan["reading_profile"],default_provider="doubao",pronunciation_lexicon_version=version,
         source_board_revision=expected,utterances=utterances))


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--groups",type=Path,default=Path(__file__).with_name("groups.json"))
    args=p.parse_args()
    prepare(args.source,args.output,read(args.groups))
