"""Derive a spoken teaching edition of the two M1 excerpts. From engine/:

PYTHONPATH=. python examples/m1/prepare_cases.py ../archive/current/pages /tmp/m1-read
PYTHONPATH=. python examples/m1/make_teaching.py /tmp/m1-read /tmp/m1-teaching

Output is a project accepted by the audio/render stages. Use a new destination.
"""

import argparse
import hashlib
import json
import shutil
import tempfile
from collections import Counter
from fractions import Fraction
from pathlib import Path

from jsonschema import Draft202012Validator
from handwriting_board.math_lexicon import apply_lexicon
from handwriting_board.reading_retrieval import enable_reading_retrieval


# unit id, teaching role, aim, mathematical claim, complete spoken explanation
LESSON = [
    ("p1_01", "definition", "了解累次积分在算什么", "二重积分写成两个依次计算的定积分",
     "怎样计算区域上的二重积分？我们以连续函数为例，先沿一个方向求定积分，再沿另一个方向求定积分。这样依次计算，就叫做累次积分。"),
    ("p1_03", "reason", "从区域读出积分限", "积分限由所给区域的不等式确定",
     "要把这两次积分写下来，得先说清楚积分区域。一个变量可以走多远，另一个变量被限制在哪里，这些信息都藏在区域的不等式里。"),
    ("p1_04", "choice", "识别所选的积分次序", "先对 y 积分，再对 x 积分",
     "我们选先对 y 积分、再对 x 积分的次序。第一步把 x 暂时固定，只观察 y 能怎样变化。"),
    ("p1_05", "definition", "用一个外区间和一对边界确定区域", "a≤x≤b，φ₁(x)≤y≤φ₂(x)",
     "先看横向，x 可以从 a 取到 b，包括两端。对每个这样的 x，y 从 phi 下标一在 x 处的值，取到 phi 下标二在 x 处的值，也包括两端。能这样表示的区域 D，称为 x 型区域。"),
    ("p1_09", "interpretation", "将上下限解释为竖直截线的端点", "固定 x 时，下端 φ₁(x)，上端 φ₂(x)",
     "固定一个 x，想象从这个位置画一条竖线。竖线落在区域内的那一段，下端由 phi 下标一给出，上端由 phi 下标二给出，这就是内层积分的范围。"),
    ("p1_10", "derivation", "将截线上的积分累积到整个区域", r"\int_a^b[\int_{\varphi_1(x)}^{\varphi_2(x)} f(x,y)\,dy]\,dx",
     "看方括号，先把 x 当常数，沿竖线从下边界积到上边界，对 y 积分。这样得到的值可能随 x 改变。再让 x 从 a 走到 b，对 x 积分，就把各处的贡献累积到整个区域。"),
    ("p1_14", "notation", "从简写中辨别内外层变量", r"\int_a^b dx\int_{\varphi_1(x)}^{\varphi_2(x)} f(x,y)\,dy 与带括号形式同义",
     "下一行把外层的微分符号写在前面，计算次序仍然一样。先找最里面的积分，它对 y 积分，上下限随 x 变化。算完这一步，再做外层从 a 到 b 的定积分。"),
    ("p3_01", "problem", "确定被积函数和区域", "I=∬D(x+y)dσ",
     "现在用刚才的方法算一道题。区域记作 D，被积函数是 x 加 y。我们要求的 I，就是这个函数在区域 D 上的二重积分。"),
    ("p3_03", "geometry", "识别围成区域的两条边界", "D 由 y=x² 与 y=2x 的相应弧段围成",
     "先找边界。一条曲线是抛物线，y 等于 x 平方；另一条是直线，y 等于二 x。取这两条曲线围起来的那一块区域。"),
    ("p3_04", "choice", "解释为什么先积 y", "竖向截线在两条边界间形成一个区间",
     "两条边界都已经把 y 写成 x 的函数，竖着切就很方便。所以先固定 x，对 y 积分，最后再对 x 积分。"),
    ("p3_05", "derivation", "从交点找到 x 的投影端点", "x²=2x 等价于 x(x−2)=0，解为 0 与 2",
     "外层的范围要看两个交点。让 x 平方等于二 x，移项后得到 x 乘以 x 减二这个差，乘积为零。所以两个交点的横坐标分别是零和二。"),
    ("p3_06", "geometry", "在交点之间判定上、下边界", "0≤x≤2，2x−x²=x(2−x)≥0，x²≤y≤2x",
     "在零到二之间，二 x 减 x 平方等于 x 乘以二减 x 这个差，结果非负。可见直线在上，抛物线在下。因此每取一个 x，y 都从 x 平方取到二 x。"),
    ("p3_09", "setup", "把区域和被积函数合为累次积分", r"I=\int_0^2[\int_{x^2}^{2x}(x+y)\,dy]\,dx",
     "把区域信息放回积分里。内层保留整个被积函数 x 加 y，对 y 从 x 平方积到二 x。等内层算完，再对 x 从零积到二。"),
    ("p3_10", "calculation", "求关于 y 的原函数并代入上下限", "F(x,y)=xy+y²/2，F(x,2x)−F(x,x²)",
     "对 y 积分时，x 是常数，所以 x 这一项得到 x 乘 y，y 这一项得到 y 平方的一半。把两项合起来，先代入上限二 x，再减去代入下限 x 平方的值。"),
    ("p3_13", "conclusion", "整理上限减下限并算出精确结果", "∫₀²(4x²−x³−x⁴/2)dx=52/15",
     "上限给出四倍的 x 平方，下限给出 x 的三次方加上 x 四次方的一半。用前者减去整个后者，后面的两项都带负号。最后逐项对 x 从零积到二，得到十五分之五十二。"),
]


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audit_strokes(pages, rows):
    expected = {(p["page_id"], e["id"], s["id"]): s["object_id"]
                for p in pages for e in p["elements"] for s in e["strokes"]}
    seen = Counter()
    for row in rows:
        for binding in row["bindings"]:
            if "spoken_span" in binding or binding["policy"] == "word_anchor":
                raise ValueError("This edition requires new offsets for a word-anchored source")
            for stroke in binding["stroke_ids"]:
                key = (row["page_id"], binding["element_id"], stroke)
                if expected.get(key) not in binding["object_ids"]:
                    raise ValueError(f"Stroke or object reference changed: {key}")
                seen[key] += 1
    if set(seen) != set(expected) or any(n != 1 for n in seen.values()):
        raise ValueError("Derived utterances do not cover every selected stroke once")
    return dict(Counter(k[0] for k in seen))


def audit_math(rows):
    # F(x,y)=xy+y²/2. At y=c*x**n it becomes c*x**(n+1)+(c²/2)*x**(2*n).
    powers = Counter()
    for sign, c, n in [(1, 2, 1), (-1, 1, 2)]:
        powers[n + 1] += sign * c
        powers[2*n] += Fraction(sign*c*c, 2)
    if powers != {2: 4, 3: -1, 4: Fraction(-1, 2)}:
        raise ValueError("Upper-minus-lower simplification differs")
    total = sum(Fraction(v * 2**(p+1), p+1) for p, v in powers.items())
    if total != Fraction(52, 15):
        raise ValueError("Integral differs")
    required_phrases = {
        "p1_05": ["x 可以从 a 取到 b", "y 从 phi 下标一在 x 处的值", "取到 phi 下标二在 x 处的值"],
        "p1_10": ["先把 x 当常数", "对 y 积分", "再让 x 从 a 走到 b"],
        "p3_09": ["x 加 y", "对 y 从 x 平方积到二 x", "对 x 从零积到二"],
        "p3_10": ["y 平方的一半", "先代入上限二 x", "再减去代入下限 x 平方的值"],
        "p3_13": ["整个后者", "两项都带负号", "十五分之五十二"],
    }
    for row in rows:
        if any(x not in row["spoken_text"] for x in required_phrases.get(row["id"], [])):
            raise ValueError("Scope wording differs for " + row["id"])
    return {"method": "exact rational polynomial substitution and integration; expected phrase assertions",
            "claims": required_phrases, "intersection_factorization": "x²−2x=x(x−2), roots 0 and 2",
            "boundary_order": "2x−x²=x(2−x)≥0 for 0≤x≤2",
            "upper_minus_lower_coefficients_by_power": {str(p): str(v) for p, v in sorted(powers.items())},
            "exact_integral": str(total), "human_math_review": "pending", "listening_review": "pending"}


def derive(source, output):
    source, output = source.resolve(), output.resolve()
    if output.exists() or output.is_relative_to(source) or source.is_relative_to(output):
        raise ValueError("Choose a new destination outside the source project")
    config = read_json(source / "project.yaml")
    pages = [read_json(source / path) for path in config["pages"]]
    original = source / "narration" / "plan.json"
    plan = read_json(original)
    rows = plan["utterances"]
    groups = read_json(Path(__file__).with_name("groups.json"))
    frozen = {g["id"]: g for g in groups}
    revision = hashlib.sha256(json.dumps([config, pages], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if plan["mode"] != "read_only" or plan["schema_version"] != "1.0" or plan["board_revision"] != revision:
        raise ValueError("Expected the verified v1 M1 excerpt from prepare_cases.py")
    if [r["id"] for r in rows] != [spec[0] for spec in LESSON]:
        raise ValueError("Unexpected speech-unit selection or order")
    if any(file_hash(source / p["source_file"]) != p["source_sha256"] for p in pages):
        raise ValueError("A source image differs from its reviewed board IR")
    for row, (uid, role, goal, claim, spoken) in zip(rows, LESSON):
        group = frozen[uid]
        if row["source_refs"] != group["cue_ids"] or row["spoken_text"] != group["text"]:
            raise ValueError("Mismatch with frozen script or references for " + uid)
        row["source_spoken_text"] = row["spoken_text"]
        row.update(step_role=role, teaching_goal=goal, confirmed_math=claim, spoken_text=spoken,
                   tts_text=spoken, subtitle_text=spoken, review_status="draft")
        for key in ("pronunciation_spans", "phrase_breaks", "protected_terms"):
            row.pop(key, None)
    plan.update(schema_version="2.0", mode="teaching_explain", default_provider="doubao", source_plan_sha256=file_hash(original),
                pronunciation_lexicon_version=apply_lexicon(rows))
    enable_reading_retrieval(rows)
    for row in rows:
        for span in row.get("pronunciation_spans", []):
            if row["spoken_text"][span["start"]:span["end"]] != span["text"]:
                raise ValueError("Stale pronunciation span: " + row["id"])
    schema = Path(__file__).resolve().parents[2] / "handwriting_board/schemas/narration_plan_v2.json"
    Draft202012Validator(read_json(schema)).validate(plan)
    report = audit_math(rows)
    report.update(source_plan_sha256=plan["source_plan_sha256"], board_revision=revision,
                  stroke_counts=audit_strokes(pages, rows), units=len(rows),
                  source_image_sha256={p["source_file"]: p["source_sha256"] for p in pages})
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".teaching-") as parent:
        stage = Path(parent) / "project"
        stage.mkdir()
        shutil.copy2(source / "project.yaml", stage / "project.yaml")
        shutil.copytree(source / "input", stage / "input")
        for path in config["pages"]:
            (stage / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / path, stage / path)
        save_json(stage / "narration/plan.json", plan)
        save_json(stage / "qa/teaching_math.json", report)
        stage.rename(output)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(json.dumps(derive(args.source, args.output), ensure_ascii=True))
