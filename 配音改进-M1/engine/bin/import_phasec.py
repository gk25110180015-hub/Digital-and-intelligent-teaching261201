"""Build a byte-preserving per-character index of the pinned graphics.txt snapshot."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile

UPSTREAM = "https://github.com/skishore/makemeahanzi"
COMMIT = "bddc96d41bef78427ed0e034e9f7e31d71fd1b92"
GRAPHICS_SHA256 = "a28c478b5178e98f67f510b2d52fde08a69dc664654ef43498253b9b764d46ee"
LICENSE_SHA256 = "3a5e90c0957524a89e48203febcd4492ca4393678abaa7e5b4d70f3ff32b386d"
PILOT = "累次积分先后积分"
PACKAGE = Path(__file__).resolve().parents[1]/"handwriting_board"


def hanzi_counts(text):
    return Counter(c for c in text if "\u3400" <= c <= "\u9fff")


def build(source, destination, extra="", full=False):
    source = Path(source)
    destination = Path(destination)
    raw = (source/"graphics.txt").read_bytes()
    if sha256(raw).hexdigest() != GRAPHICS_SHA256:
        raise ValueError("graphics.txt 与固定上游版本不一致")
    if sha256((source/"APL/english/ARPHICPL.TXT").read_bytes()).hexdigest() != LICENSE_SHA256:
        raise ValueError("APL 英文许可与固定上游版本不一致")
    catalogue = json.loads((PACKAGE/"sample_integrals.json").read_text())
    pages = {}
    counts = Counter()
    for image_hash, page in catalogue.items():
        chars = hanzi_counts("".join(block["content"] for block in page["blocks"]))
        pages[str(page["sample_index"])] = {"image_sha256":image_hash,"counts":dict(sorted(chars.items()))}
        counts.update(chars)
    required = set(counts) | set(hanzi_counts(PILOT + extra))
    destination.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        stage = Path(temp)/"index"
        stage.mkdir()
        records = {}
        total = 0
        for total, line in enumerate(raw.splitlines(keepends=True),1):
            row = json.loads(line)
            char = row["character"]
            if not full and char not in required:
                continue
            if len(char)!=1 or char in {"/","\\"} or char in records:
                raise ValueError(f"无效或重复的字符记录 {char!r}")
            paths, medians = row["strokes"], row["medians"]
            if not paths or len(paths) != len(medians) or not all(
                    isinstance(p,str) and p.startswith("M") and p.strip().endswith("Z")
                    and len(m)>=2 and all(len(pt)==2 for pt in m)
                    for p,m in zip(paths,medians)):
                raise ValueError(f"{char} 笔画轮廓或中线不完整")
            (stage/(char+".json")).write_bytes(line)
            records[char] = {"line":total,"strokes":len(paths),"sha256":sha256(line).hexdigest()}
        if required - records.keys():
            raise ValueError(f"缺少字形 {sorted(required - records.keys())}")
        shutil.copy2(source/"COPYING",stage/"COPYING")
        shutil.copytree(source/"APL",stage/"APL")
        report = {"upstream":UPSTREAM,"commit":COMMIT,"graphics_sha256":GRAPHICS_SHA256,
                  "built_at":datetime.now(timezone.utc).isoformat(),"graphics_records":total,
                  "license":"Arphic Public License","data_modifications":"None. Each JSON is an exact line of graphics.txt.",
                  "pages":pages,"unique_page_characters":len(counts),"page_occurrences":sum(counts.values()),
                  "page_strokes":sum(count*records[ch]["strokes"] for ch,count in counts.items()),
                  "pilot":PILOT,"pilot_hanzi_strokes":sum(records[c]["strokes"] for c in PILOT),
                  "records":dict(sorted(records.items()))}
        (stage/"manifest.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
        (stage/"NOTICE.md").write_text(
            f"# Make Me a Hanzi 图形数据\n\n所有字符 JSON 均逐行取自版本 {COMMIT} 的 graphics.txt，保留上游笔画次序、SVG 轮廓和中线。\n\n"
            f"[固定来源]({UPSTREAM}/tree/{COMMIT}) · [英文 APL 原文](APL/english/ARPHICPL.TXT) · [上游来源声明](COPYING)\n")
        if destination.exists():
            for file in stage.rglob("*"):
                if file.is_file() and file.name!="manifest.json":
                    old = destination/file.relative_to(stage)
                    if not old.is_file() or old.read_bytes()!=file.read_bytes():
                        raise ValueError(f"已有不同的数据索引，请指定新目录 {destination}")
            saved = json.loads((destination/"manifest.json").read_text())
            if saved["records"] != report["records"]:
                raise ValueError("已有索引的字符集合不同，请指定新目录")
            return saved
        stage.rename(destination)
        return report


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path,help="含 graphics.txt、COPYING 和 APL/ 的目录")
    p.add_argument("--output",type=Path,default=PACKAGE/"phasec_data")
    p.add_argument("--extra",default="",help="为其他输入补充所需汉字")
    p.add_argument("--all",action="store_true",help="导出整个固定版本")
    args=p.parse_args()
    data=build(args.source,args.output,args.extra,args.all)
    print({k:data[k] for k in ("commit","graphics_records","unique_page_characters","page_occurrences","page_strokes","pilot_hanzi_strokes")})
