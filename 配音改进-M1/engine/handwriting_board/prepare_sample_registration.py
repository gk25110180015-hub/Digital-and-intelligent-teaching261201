"""Rebuild verified sample Hanzi boxes from source transcriptions and Tesseract."""
import argparse
from collections import defaultdict
import hashlib
import io
import json
from pathlib import Path
import subprocess

import numpy as np
from PIL import Image, ImageOps


def is_hanzi(char):
    return len(char) == 1 and "\u3400" <= char <= "\u9fff"


def unique_alignment(source, observed):
    """Pairs present in every longest common subsequence, grouped by match rank."""
    a, b = len(source), len(observed)
    front = np.zeros((a+1,b+1),dtype=int)
    back = front.copy()
    for i in range(a):
        for j in range(b):
            front[i+1,j+1] = front[i,j]+1 if source[i]==observed[j] else max(front[i,j+1],front[i+1,j])
    for i in range(a-1,-1,-1):
        for j in range(b-1,-1,-1):
            back[i,j] = back[i+1,j+1]+1 if source[i]==observed[j] else max(back[i+1,j],back[i,j+1])
    ranks = defaultdict(list)
    total = front[a,b]
    for i in range(a):
        for j in range(b):
            if source[i]==observed[j] and front[i,j]+1+back[i+1,j+1]==total:
                ranks[int(front[i,j])].append((i,j))
    return [pairs[0] for _,pairs in sorted(ranks.items()) if len(pairs)==1]


def ocr_boxes(crop, language):
    padded = ImageOps.expand(crop, border=18, fill="white")
    data = io.BytesIO()
    padded.save(data, format="PNG")
    output = subprocess.run(["tesseract","stdin","stdout","-l",language,"--psm","7","makebox"],
                            input=data.getvalue(),capture_output=True,check=True,timeout=45)
    observations = []
    for line in output.stdout.decode("utf8").splitlines():
        fields = line.split()
        if len(fields) == 6 and is_hanzi(fields[0]):
            left,bottom,right,top = map(int, fields[1:5])
            observations.append((fields[0],[left-18,padded.height-top-18,right-18,padded.height-bottom-18]))
    return observations


def matching_boxes(text, observations):
    chars = [(i,c) for i,c in enumerate(text) if is_hanzi(c)]
    return {chars[i][0]: observations[j][1] for i,j in unique_alignment(
        [k[1] for k in chars], [c for c,_ in observations])}


def snap_box(ink, box):
    """Use complete source-ink runs at each edge, rejecting ambiguous cuts."""
    height,width = ink.shape
    x0,y0,x1,y1 = box
    if not 0 <= x0 < x1 <= width or x1-x0 > height*1.5:
        return
    occupied = ink.any(axis=0)
    # Both OCR bounds must align with genuine inter-glyph whitespace.
    edges = np.diff(np.r_[False,occupied,False].astype(int))
    lefts = np.where(edges==1)[0]
    rights = np.where(edges==-1)[0]
    if not len(lefts):
        return
    left = int(lefts[np.argmin(abs(lefts-x0))])
    right = int(rights[np.argmin(abs(rights-x1))])
    tolerance = max(2,height*.12)
    if max(abs(left-x0), abs(right-x1))>tolerance or right <= left or right-left<height*.32:
        return
    ys = np.where(ink[:,left:right].any(axis=1))[0]
    if not len(ys) or max(abs(int(ys.min())-y0),abs(int(ys.max())+1-y1))>height*.16:
        return
    return [left,int(ys.min()),right,int(ys.max())+1]


def register(crop, text, offset):
    a = matching_boxes(text, ocr_boxes(crop,"chi_sim+eng"))
    b = matching_boxes(text, ocr_boxes(crop,"chi_sim"))
    ink = np.asarray(crop.convert("RGB")).min(axis=2)<167
    accepted = []
    for index in sorted(a.keys() & b.keys()):
        box = snap_box(ink, a[index])
        if box is None or box != snap_box(ink, b[index]):
            continue
        x0,y0,x1,y1 = box
        ox,oy = offset
        accepted.append((index,[x0+ox,y0+oy,x1+ox,y1+oy]))
    return [[text[i],box] for n,(i,box) in enumerate(accepted)
            if (n==0 or accepted[n-1][1][2]<=box[0]) and
               (n+1==len(accepted) or box[2]<=accepted[n+1][1][0])]


# Left edges (in a 1089-wide preview) of contiguous CJK text runs, transcribed
# and visually registered against each of the four specific SHA-256 originals.
# Math, Latin text and Chinese punctuation delimit the runs and stay separate.
RUN_STARTS = {
    1:{1:[69],2:[68,594],3:[68],4:[68,142],5:[68],
       7:[68,149,198,293,367,432,599,829,902,973],8:[88,172,268],10:[68]},
    2:{1:[69],2:[69,143],3:[69],5:[69,150,199,296],7:[69,377,425]},
    3:{1:[69],2:[69],4:[69,150,304,412],
       5:[69,107,180,281,608,767],7:[69]},
    4:{1:[68],2:[68],4:[68,150,303,411],5:[68,106,180],6:[68],
       8:[68],10:[68],11:[68,185,710],12:[68]},
}


def verified_boxes(image, block, sample_index, row):
    import re
    segments = re.findall(r"[\u3400-\u9fff]+",block["content"])
    starts = RUN_STARTS[sample_index][row]
    if len(starts) != len(segments):
        raise ValueError("已核对的中文分段与本行转写不符")
    scale = image.width/1089
    pitch = (34.15 if sample_index in (1,2) and row==1 else 23.9)*scale
    _,top,_,bottom = block["bbox"]
    ink=np.asarray(image.crop((0,top,image.width,bottom)).convert("RGB")).min(axis=2)<167
    # A glyph may have several components. Only cut in clear whitespace near
    # the hand-registered character-cell boundaries; touching glyphs are omitted.
    occupied=ink.any(axis=0)
    blank=np.where(~occupied)[0]
    registered=[]
    for run, start in zip(segments,starts):
        boundaries=[]
        for i in range(len(run)+1):
            ideal=(start*scale-.5)+i*pitch
            local = blank[np.abs(blank-ideal)<pitch*.145]
            boundaries.append(int(local[np.argmin(np.abs(local-ideal))]) if len(local) else None)
        for char,left,right in zip(run,boundaries,boundaries[1:]):
            if left is None or right is None or left>=right:
                continue
            ys,xs=np.nonzero(ink[:,left:right])
            if not len(ys):
                continue
            box=[int(xs.min())+left,int(ys.min())+top,int(xs.max())+left+1,int(ys.max())+top+1]
            if not pitch*.27<box[2]-box[0]<pitch*1.08:
                continue
            registered.append([char,box])
    return registered


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ocr-audit", action="store_true", help="compare OCR makebox hypotheses against the visually registered runs")
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    sample = json.loads(Path(__file__).with_name("sample_integrals.json").read_text())
    data = {}
    for p in sorted(args.input.rglob("*.png")):
        digest = hashlib.sha256(p.read_bytes()).hexdigest()
        if digest not in sample:
            continue
        rows = {}
        with Image.open(p) as image:
            for n,block in enumerate(sample[digest]["blocks"],1):
                if block["role"] in {"derivation","formula"}:
                    continue
                bbox = block["bbox"]
                registered = verified_boxes(image,block,sample[digest]["sample_index"],n)
                if args.ocr_audit:
                    guesses = register(image.crop(bbox),block["content"],bbox[:2])
                    print(f"{sample[digest]['sample_index']}/{n}: exact OCR agreements {sum(v in registered for v in guesses)}/{len(guesses)}")
                if registered:
                    rows[f"e{n:03}"] = registered
        data[digest] = rows
    if set(data)!=set(sample):
        raise ValueError("注册表需覆盖所有四张已核对的原图")
    args.output.write_text(json.dumps(data,ensure_ascii=False,indent=1)+"\n",encoding="utf8")
    print("registered",sum(len(boxes) for rows in data.values() for boxes in rows.values()),"Hanzi boxes")


if __name__=="__main__":
    main()
