"""Generate the line-by-line teaching edition from the reviewed four-page project.

From engine/: PYTHONPATH=. python examples/m1/revise_lesson.py ORIGINAL_PAGES NEW_DIR
"""

import argparse
import hashlib
import json
import shutil
import tempfile
from copy import deepcopy
from fractions import Fraction
from pathlib import Path

from jsonschema import Draft202012Validator

from examples.m1.lesson_word_anchors import refine_steps
from examples.m1.make_teaching import audit_strokes, file_hash, read_json, save_json
from handwriting_board.math_lexicon import apply_lexicon
from handwriting_board.reading_retrieval import enable_reading_retrieval


# The left column is the concatenated semantic labels of consecutive original
# bindings (including structural glyphs). Each right column is spoken in order.
# The complete cue is synthesized once; steps only locate the concurrent writing.
SCRIPT = {
    "p1_01": ("title", "引入累次积分", [
        ("累次积分", "我们来看累次积分。")]),
    "p1_02": ("definition", "说明两个定积分依次计算", [
        ("累次积分是把二重积分", "累次积分，就是把一个二重积分"),
        ("化成两个定积分", "化成两个定积分，"),
        ("依次计算。", "先算里面的，再算外面的。")]),
    "p1_03": ("reason", "从区域确定积分范围", [
        ("关键是把积分区域", "这一行的关键，是把积分区域说清楚。"),
        ("用不等式准确表示出来。", "要用不等式把它准确地表示出来，这样才能定出积分限。")]),
    "p1_04": ("choice", "先对 y 积分，再对 x 积分", [
        ("先积y", "这里先积 y，"),
        ("再积x", "再对外层的变量 x 积分。")]),
    "p1_05": ("setup", "用点的集合描述区域 D", [
        ("若D={(x,y)|", "我们把区域 D 写成点的集合，每个点的坐标是 x 和 y。")]),
    "p1_06": ("bounds", "写出 a≤x≤b", [
        ("a≤x≤b,", "从左往右读，a 小于等于 x，x 又小于等于 b，两个端点都包括。")]),
    "p1_07": ("bounds", "φ₁(x)≤y≤φ₂(x)", [
        ("φ1(x)≤y", "对每个这样的 x，phi 一在 x 处的值小于等于 y，"),
        ("≤φ2(x)},", "而 y 又小于等于 phi 二在 x 处的值。")]),
    "p1_08": ("definition", "命名 x 型区域", [
        ("则称D为x型区域。", "能用这两个条件描述的区域 D，叫做 x 型区域。")]),
    "p1_09": ("interpretation", "固定 x 后沿竖向截线取 y", [
        ("固定x后，", "固定 x 后，想象过这里画一条竖线。"),
        ("y从下边界φ1(x)", "沿着竖线，y 从下边界 phi 一在 x 处的值出发，"),
        ("变化到上边界φ2(x)，", "一直取到上边界 phi 二在 x 处的值。")]),
    "p1_10": ("interpretation", "先积 y，再使 x 扫过闭区间", [
        ("先对y积分，", "沿这段竖线，先对 y 积分。"),
        ("再让x在[a,b]上变化，得到", "再让 x 在闭区间 a 到 b 上变化，竖线就扫过整个区域。")]),
    "p1_11": ("equation", "等式左边的积分对象", [
        ("∬Df(x,y)dσ=", "把这个过程写成等式。左边是函数 f 在区域 D 上的二重积分，自变量是 x 和 y。")]),
    "p1_12": ("outer", "外层 x 从 a 到 b", [
        ("∫ab[", "右边先写外层的积分号，x 的范围从 a 到 b。")]),
    "p1_13": ("inner", "内层上下限、被积函数与内外层微分", [
        ("∫φ1(x)", "括号里是内层积分，下限是 phi 一在 x 处的值，"),
        ("φ2(x)", "上限是 phi 二在 x 处的值。"),
        ("f(x,y)dy", "被积函数是 f，这一步对 y 积分，"),
        ("]dx.", "再在括号外对 x 积分。")]),
    "p1_14": ("notation", "引出同一等式的简写", [
        ("也常简写为", "这个等式还有一种常用的简写。")]),
    "p1_15": ("equation", "识别简写中相同的左端", [
        ("∬Df(x,y)dσ=", "等号左边照写，仍然是 f 在区域 D 上的二重积分。")]),
    "p1_16": ("notation", "外层微分前置，内层先算", [
        ("∫abdx", "右边先写从 a 到 b 的积分，把外层的微分 d x 写在前面。"),
        ("∫φ1(x)φ2(x)", "接着写内层积分，下限是 phi 一在 x 处的值，上限是 phi 二在 x 处的值。"),
        ("f(x,y)dy.", "对 f 先积 y，这个计算次序和上一行一样。")]),
    "p3_01": ("title", "进入例题", [("例题", "用一道例题试试这个方法。")]),
    "p3_02": ("problem", "读清目标量和被积函数", [
        ("计算I=", "题目要求计算 I。"),
        ("∬D(x+y)dσ,", "它是 x 加 y 在区域 D 上的二重积分。")]),
    "p3_03": ("geometry", "认出区域的两条边界", [
        ("其中D是曲线y=x2", "其中一条边界曲线是抛物线，y 等于 x 平方，"),
        ("与y=2x", "另一条是直线，y 等于二 x。"),
        ("所围成的区域。", "它们围起来的部分就是区域 D。")]),
    "p3_04": ("choice", "由边界形式选择次序", [
        ("解（先积y", "两条边界都把 y 写成了 x 的函数，所以先积 y，"),
        ("再积x）：", "再积 x。")]),
    "p3_05": ("intersection", "x²=2x 的两个交点横坐标", [
        ("两条曲线的交点满足", "先找两条曲线的交点。交点处，两个表达式给出同一个 y，"),
        ("x2=2x，", "所以 x 平方等于二 x。"),
        ("所以x=0,2。", "移项、提取公因式 x，解得 x 等于零或二。")]),
    "p3_06": ("setup", "把有界区域写成不等式", [
        ("区域可表示为", "有了交点，就可以用不等式表示这块区域了。")]),
    "p3_07": ("outer_bounds", "0≤x≤2", [
        ("D={(x,y)|", "区域 D 里的点要同时满足两个条件。"),
        ("0≤x≤2,", "第一个条件是 x 在零和二之间，包括两个端点。")]),
    "p3_08": ("inner_bounds", "x²≤y≤2x", [
        ("x2≤y", "固定这样的 x，抛物线在下面，所以 y 至少是 x 平方，"),
        ("≤2x}.", "直线在上面，所以 y 最大是二 x。")]),
    "p3_09": ("setup", "I=∫₀² dx ∫(x+y)dy，内限为 x² 到 2x", [
        ("因此I=∫02dx", "因此，I 的外层是对 x 从零到二积分。"),
        ("∫x22x", "内层的下限是 x 平方，上限是二 x，"),
        ("(x+y)dy", "这里对整个 x 加 y 关于 y 积分。")]),
    "p3_10": ("calculation", "保留外层，先求内层", [
        ("=∫02[", "计算时先抄下外层零到二的积分号，方括号里来算内层。")]),
    "p3_11": ("antiderivative", "关于 y 的原函数 xy+y²/2", [
        ("xy", "对 y 积分，x 当作常数，第一项就得到 x 乘 y。"),
        ("+y22fraction_bar", "第二项对 y 积分，得到 y 平方的一半，把两项相加。")]),
    "p3_12": ("substitution", "F(x,2x)−F(x,x²)", [
        ("]x2", "方括号右下角记下限 x 平方，"),
        ("2xdx", "右上角记上限二 x。对 x 的积分留到最后算。")]),
    "p3_13": ("simplification", "上限代入后减整个下限值", [
        ("=∫02(", "接下来，对 x 从零到二积分。"),
        ("4x2", "代入上限，两项合起来是四倍的 x 平方。"),
        ("-x3", "减去下限的值，先减 x 的三次方，"),
        ("-12fraction_barx4)dx", "还要减去 x 四次方的一半。")]),
    "p3_14": ("result", "积分的精确值 52/15", [
        ("=5215fraction_bar.", "最后逐项积分，代入二和零，结果是十五分之五十二。")]),
}


# Brief explanations over a fully written expression. Target IDs come from the
# inherited bindings and are checked against the original strokes by audit_strokes.
OBSERVE = {
    "p1_13": ("先算内层", "现在对照这对方括号，先把 x 看成常数，算完里面的积分，再算外面这一层。",
               {"p1_12": [3], "p1_13": [19]}),
    "p3_12": ("辨认代入顺序", "看清方括号右边的两个数式。要先代入上限，再减去代入下限所得的整个值。",
               {"p3_12": [0, 1, 2, 3, 4]}),
}


def compile_steps(row, spec):
    start = 0
    text = ""
    steps = []
    bindings = row["bindings"]
    for board, clause in spec:
        end = start
        tokens = ""
        while end < len(bindings) and len(tokens) < len(board):
            tokens += bindings[end]["semantic"]
            end += 1
        if tokens != board:
            raise ValueError(f"{row['id']}: changed binding group {board!r} (found {tokens!r})")
        anchor = clause.rstrip("，。？！")
        if not anchor or not tokens:
            raise ValueError(f"{row['id']}: empty step")
        steps.append(dict(board_text=board, anchor_text=anchor, spoken_span=[len(text), len(text)+len(anchor)],
                          binding_indices=list(range(start, end))))
        text += clause
        start = end
    if start != len(bindings):
        raise ValueError(f"{row['id']}: unassigned source bindings")
    return text, refine_steps(row, text, steps)


def board_revision(config, pages):
    return hashlib.sha256(json.dumps([config, pages], sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def set_text(row, text):
    row.update(spoken_text=text, tts_text=text, subtitle_text=text)
    for field in ("pronunciation_spans", "protected_terms", "phrase_breaks"):
        row.pop(field, None)


def make_observation(row, source_rows):
    goal, text, targets = OBSERVE[row["id"]]
    refs = []
    prior = {r["id"]: r for r in source_rows if r["page_id"] == row["page_id"]}
    for uid, indices in targets.items():
        for idx in indices:
            binding = prior[uid]["bindings"][idx]
            refs.extend(dict(element_id=binding["element_id"], object_id=obj) for obj in binding["object_ids"])
    obs = deepcopy(row)
    set_text(obs, text)
    obs.update(id=row["id"]+"_observe", bindings=[], board_steps=[], step_role="observe", teaching_goal=goal,
               confirmed_math=goal, source_refs=list(targets), pause_after_ms=360, visual_policy="observe", visible_refs=refs)
    return obs


def review_table(rows):
    parts = ["# 逐行讲写对照", "", "每个编号对应一个整句音频。书写按本行各子步推进，题干入场已完整显示。",
             "观察段保持当前画面。听审记录在听评后填写。"]
    for row in rows:
        parts.extend(["", f"## {row['id']}　{row['teaching_goal']}", "",
                      f"板书原文　{row['source_text']}", "", f"整句讲稿　{row['spoken_text']}", ""])
        if not row["board_steps"]:
            parts.append("观察已写完的方括号与积分结构，本段无新增笔画。")
        for step in row["board_steps"]:
            parts.append(f"- {step['board_text']}　对应「{step['anchor_text']}」")
    return "\n".join(parts) + "\n"


def revise(source, output):
    source, output = source.resolve(), output.resolve()
    if output.exists() or output.is_relative_to(source) or source.is_relative_to(output):
        raise ValueError("Output must be a new directory independent of the original project")
    config = read_json(source / "project.yaml")
    plan_path = source / "narration/plan.json"
    old = read_json(plan_path)
    all_pages = [read_json(source / p) for p in config["pages"]]
    if old["mode"] != "read_only" or board_revision(config, all_pages) != old["board_revision"]:
        raise ValueError("Original board revision does not match its reviewed plan")
    source_rows = [u for u in old["utterances"] if u["page_id"] in {"page_01", "page_03"}]
    if [u["id"] for u in source_rows] != list(SCRIPT):
        raise ValueError("Expected the original 16 formula and 14 example writing cues")
    chosen = [(path,p) for path,p in zip(config["pages"], all_pages) if p["page_id"] in {"page_01", "page_03"}]
    selected = [p for _,p in chosen]
    config["pages"] = [path for path,_ in chosen]
    config["groups"] = [dict(title=p["page_id"], filename=p["page_id"]+".mp4", pages=[i])
                        for i,p in enumerate(selected)]
    config["settings"].update(fps=50, phase_c_min_stroke_frames=2)
    rows = []
    for src in source_rows:
        if src.get("needs_reading_review"):
            raise ValueError("An original cue requires review: " + src["id"])
        row = deepcopy(src)
        goal_role, claim, spec = SCRIPT[row["id"]]
        text, steps = compile_steps(row, spec)
        set_text(row, text)
        row.update(source_spoken_text=src["spoken_text"], source_refs=[src["id"]], review_status="draft",
                   step_role=goal_role, teaching_goal=claim, confirmed_math=src["source_text"], board_steps=steps)
        rows.append(row)
        if row["id"] in OBSERVE:
            rows.append(make_observation(row, rows))
    version = apply_lexicon(rows)
    enable_reading_retrieval(rows)
    for row in rows:
        for term, phones in [("累次积分", "lei3 ci4 ji1 fen1"), ("phi", "faɪ")]:
            found = [s for s in row.get("pronunciation_spans", []) if s["text"] == term and s["phonemes"] == phones]
            if len(found) != row["spoken_text"].count(term):
                raise ValueError(f"{row['id']}: course reading {term}/{phones} not applied")
    plan = dict(schema_version="2.0", mode="teaching_explain", default_provider="doubao", source_plan_sha256=file_hash(plan_path),
                reading_profile=old["reading_profile"], pronunciation_lexicon_version=version,
                board_revision=board_revision(config, selected), source_board_revision=old["board_revision"],
                utterances=rows)
    schema = Path(__file__).resolve().parents[2] / "handwriting_board/schemas/narration_plan_v2.json"
    Draft202012Validator(read_json(schema)).validate(plan)
    stroke_counts = audit_strokes(selected, rows)
    # ∫₀² [4x² − x³ − x⁴/2] dx. Exact coefficient, bound and power arithmetic.
    total = sum(c * Fraction(2**(power+1), power+1) for power,c in [(2,4), (3,-1), (4,Fraction(-1,2))])
    if total != Fraction(52,15):
        raise ValueError("Integral verification failed")
    report = dict(source_plan_sha256=plan["source_plan_sha256"], source_board_revision=old["board_revision"],
                  board_revision=plan["board_revision"], units=len(rows), writing_and_prompt_cues=len(SCRIPT),
                  observation_cues=len(OBSERVE), steps=sum(len(u["board_steps"]) for u in rows),
                  stroke_counts=stroke_counts, exact_integral=str(total), human_listening="pending",
                  reading_policy="希腊字母采用课程英文读名。单下标直接读数，如 phi 一、phi 二。")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".line-edition-", dir=output.parent) as temp:
        stage = Path(temp)/"project"
        save_json(stage / "project.yaml", config)
        for path,p in chosen:
            image = p["source_file"]
            if file_hash(source / image) != p["source_sha256"]:
                raise ValueError("Source image hash mismatch")
            for rel in (image, path):
                target = stage / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source / rel, target)
        save_json(stage / "narration/plan.json", plan)
        save_json(stage / "qa/teaching_math.json", report)
        (stage / "qa/逐行讲写对照.md").write_text(review_table(rows), encoding="utf-8")
        stage.rename(output)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(json.dumps(revise(args.source, args.output), ensure_ascii=True))
