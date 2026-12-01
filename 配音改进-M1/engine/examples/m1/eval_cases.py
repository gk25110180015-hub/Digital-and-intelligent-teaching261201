"""Offline, versioned inputs and listening criteria from the brief, Appendix C.

Run with --output PATH to export the complete frozen manifest as UTF-8 JSON.
No speech service is invoked. Character ranges use Python Unicode indices [start, end).
"""

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path


# id | source formula or text | fixed spoken wording | audible scope anchors
SHORT_ROWS = """A01|累次积分定义|累次积分，是把二重积分化成两个定积分，依次计算。|累次积分/二重积分/两个定积分/依次计算
A02|φ₁(x) ≤ y ≤ φ₂(x)|phi 下标一在 x 处的值，小于等于 y，y 又小于等于 phi 下标二在 x 处的值。|phi 下标一在 x 处的值/小于等于 y/小于等于 phi 下标二在 x 处的值
A03|φ₁(x) ≤ y ≤ φ₂(x)，x 固定|固定 x 后，y 从下边界 phi 下标一在 x 处的值，变化到上边界 phi 下标二在 x 处的值。|固定 x/下边界 phi 下标一/上边界 phi 下标二
A04|ψ₁(y) ≤ x ≤ ψ₂(y)|psi 下标一在 y 处的值，小于等于 x，x 又小于等于 psi 下标二在 y 处的值。|psi 下标一在 y 处的值/小于等于 x/小于等于 psi 下标二在 y 处的值
A05|D 由 y=x² 与 y=2x 的相应弧段围成|区域 D 由两条曲线围成，一条是 y 等于 x 平方，另一条是 y 等于二 x。|区域 D/两条曲线/y 等于 x 平方/y 等于二 x
A06|x²=2x ⇒ x∈{0,2}|令 x 平方等于二 x，解得 x 等于零或二。|x 平方等于二 x/x 等于零或二
A07|xy+y²/2|先取 x 与 y 的乘积，再加上 y 平方的一半。|x 与 y 的乘积/y 平方的一半
A08|F(x,2x)−F(x,x²)|先代入上限二 x，再代入下限 x 平方，用前一个值减去后一个值，作差。|上限二 x/下限 x 平方/前一个值减去后一个值/作差
A09|52/15|这一步化简，得到十五分之五十二。|十五分之五十二
A10|f(x)|这里写的是函数值，按课堂习惯读 f x。|函数值/f x
A11|f′(x)|这里的一撇表示一阶导数，读作 f 撇 x。|一阶导数/f 撇 x
A12|√(x+1)|先把 x 与一相加，再将这个和整体开平方。|x 与一相加/这个和整体开平方
B01|二重积分、三重积分、重根|前两个词是二重积分和三重积分，第三个词是方程的重根。|二重积分/三重积分/重根
B02|矩阵的第一行与行列式|先看矩阵的第一行，再计算这个方阵的行列式。|第一行/方阵的行列式
B03|连续曲线；一段歌曲；弯曲|这里写的是一条连续曲线。比较后面两个词，一段歌曲，向下弯曲。|连续曲线/一段歌曲/向下弯曲
B04|代入原式后作差|把上面的式子代入原式，再用前一个值减去后一个值，作差。|代入原式/前一个值减去后一个值/作差
B05|φ₁′(x)|先找到 phi 下标一这个函数，求它的一阶导数，再取 x 处的值。|phi 下标一/一阶导数/x 处的值
B06|ψ₂(y+h)−ψ₂(y)|先算 psi 下标二在 y 加 h 处的值，再减去同一个函数在 y 处的值。|psi 下标二在 y 加 h 处的值/减去/在 y 处的值
B07|ε>0，δ>0|epsilon 大于零，delta 也大于零。|epsilon 大于零/delta 也大于零
B08|θ∈[0,2π]|theta 属于从零到二 pi 的闭区间，两个端点都包括。|theta/从零到二 pi/闭区间/两个端点都包括
B09|μ，ν，v|前两个是希腊字母 mu 和 nu，最后一个是拉丁字母 v。|希腊字母 mu 和 nu/拉丁字母 v
B10|η，ξ，χ，ζ|请依次辨认四个希腊字母，eta、xi、chi、zeta。|eta、xi、chi、zeta
B11|Σ；∑ₖ₌₁ⁿ k²|大写 sigma 单独出现时可以表示一个字母。在右边的求和式里，k 从一取到 n，每项是 k 平方。|大写 sigma/求和式/k 从一取到 n/每项是 k 平方
B12|α₁+α₂；α₁₂|左边是 alpha 下标一加 alpha 下标二，右边只有一项，读作 alpha 下标十二。|alpha 下标一加 alpha 下标二/只有一项/alpha 下标十二
B13|1/(x+y)|分子是一，分母是 x 加 y 的和。|分子是一/分母是 x 加 y 的和
B14|1/x+y|先取 x 的倒数，再在分数外面加上 y。|x 的倒数/分数外面加上 y
B15|(x+1)²|先把 x 和一相加，再把这个和整体平方。|x 和一相加/这个和整体平方
B16|x+1²|先算一的平方，再把它与 x 相加。|一的平方/与 x 相加
B17|−x²；(−x)²|左式先算 x 平方，再取相反数。右式先取负 x，再把负 x 整体平方。|先算 x 平方/再取相反数/先取负 x/负 x 整体平方
B18|f⁻¹，此处 f 可逆|这里已经假定 f 可逆，f 的负一次上标表示 f 的反函数。|f 可逆/f 的反函数
B19|[f(x)]⁻¹，f(x)≠0|这个函数值非零，把整个函数值取倒数，得到一除以 f x。|函数值非零/整个函数值取倒数/一除以 f x
B20|f⁽ⁿ⁾(x)；[f(x)]ⁿ；f 迭代 n 次|第一式是 f 的 n 阶导数在 x 处的值。第二式是函数值的 n 次幂，第三种记法表示把函数连续作用 n 次。|n 阶导数在 x 处的值/函数值的 n 次幂/函数连续作用 n 次
B21|∂f/∂x；df/dx|在多元情形，把其余自变量固定，求 f 对 x 的偏导数。在一元情形，求 f 对 x 的导数。|其余自变量固定/f 对 x 的偏导数/一元情形/f 对 x 的导数
B22|lim(x→0) sin(x)/x=1（弧度制）|用弧度度量角。当 x 趋于零时，x 的正弦除以 x，这个商的极限等于一。|用弧度度量角/x 趋于零/x 的正弦除以 x/极限等于一
B23|∑ₖ₌₁ⁿ k²|对 k 从一到 n 求和，每项是 k 的平方。|对 k 从一到 n 求和/每项是 k 的平方
B24|在题设条件下 xₙ→x|在前面给定的条件下，数列 x 下标 n 收敛到 x。|前面给定的条件/数列 x 下标 n/收敛到 x"""

# Keep minimal-pair families in the same fold so tuning cannot target their twins.
HELD_SHORT = set("A02 A03 A04 B05 B06 B10 B12 B13 B14 B15 B16 B17 B18 B19 B20".split())
HELD_GREEK = set("eta xi omicron upsilon phi chi psi".split())

# Snapshot of engine/references/math-lexicon/greek-letters.json pronunciation field.
LETTERS = """α alpha AE1 L F AH0
β beta B EY1 T AH0
γ gamma G AE1 M AH0
δ delta D EH1 L T AH0
ε epsilon EH1 P S AH0 L AA2 N
ζ zeta Z EY1 T AH0
η eta EY1 T AH0
θ theta TH EY1 T AH0
ι iota AY2 OW1 T AH0
κ kappa K AE1 P AH0
λ lambda L AE1 M D AH0
μ mu M Y UW1
ν nu N UW1
ξ xi Z IY1
ο omicron AA1 M IH0 K R AA2 N
π pi P AY1
ρ rho R OW1
σ sigma S IH1 G M AH0
τ tau T AW1
υ upsilon AH1 P S IH0 L AA2 N
φ phi faɪ
χ chi K AY1
ψ psi saɪ
ω omega OW0 M EH1 G AH0"""

PINYIN = {
    "二重积分": "er4 chong2 ji1 fen1", "三重积分": "san1 chong2 ji1 fen1",
    "重根": "chong2 gen1", "曲线": "qu3 xian4", "歌曲": "ge1 qu3", "弯曲": "wan1 qu1",
    "作差": "zuo4 cha1", "第一行": "di4 yi1 hang2", "行列式": "hang2 lie4 shi4", "撇": "pie3",
}
GREEK = [tuple(line.split(" ", 2)) for line in LETTERS.splitlines()]

# Each row preserves the semantic unit, scene and teaching purpose. The 60–90 s
# target is editorial; actual durations are filled only after audio generation.
LONGS = [
    ("L01", "概念", "dev", "连续函数在竖向简单区域上的二重积分；φ₁(x)≤y≤φ₂(x)，a≤x≤b", [
        ("slide", "先观察区域 D 的投影。我们想知道，怎样把区域上的一次累积，改写成先后进行的两个定积分。这里假定被积函数连续，区域能用上下两条边界描述。"),
        ("animation", "在横轴上固定一个 x，画一条竖直线。它在区域内截出一段，下端在下边界 phi 下标一上，上端在上边界 phi 下标二上。沿这一小段移动时，x 固定，变化的是 y。"),
        ("hold", "请观察竖线移动时两个端点怎样变化。"),
        ("board", "现在把这段话写成积分限。先对 y 积分，下限取下边界在 x 处的值，上限取上边界在 x 处的值。算完内层积分，得到的量仍然可以随 x 改变。"),
        ("explain", "最后让 x 从投影的左端 a 走到右端 b，再对 x 积分。请对照图形检查，内层从下往上走，外层从左往右扫，两次累积恰好覆盖整个区域。"),
    ]),
    ("L02", "证明", "heldout", "若 aₙ→a，bₙ→b，则 aₙ+bₙ→a+b；ε>0", [
        ("slide", "我们用极限的定义证明两个收敛数列的和也收敛。假设数列 a 下标 n 收敛到 a，数列 b 下标 n 收敛到 b。目标是证明它们逐项相加以后，极限等于 a 加 b。"),
        ("board", "任取一个正数 epsilon。先让第一个数列的误差小于 epsilon 的一半，再让第二个数列的误差也小于这个数。两个收敛条件分别给出一个起始下标。"),
        ("explain", "要让两个条件同时成立，我们取这两个下标中较大的一个。从它起往后看，每一项都已经进入各自规定的误差范围。"),
        ("hold", "看一眼这两段下标范围重叠在哪里。"),
        ("board", "把和数列与目标值之差重新分组，用三角不等式，它的绝对值至多是两个误差绝对值的和。两项各自严格小于 epsilon 的一半，所以和严格小于 epsilon。这个论证对任意正的 epsilon 都成立，结论得证。"),
    ]),
    ("L03", "例题", "dev", "D: 0≤x≤2，x²≤y≤2x；∬D(x+y)dσ=52/15", [
        ("slide", "求 x 加 y 在区域 D 上的二重积分。边界由抛物线 y 等于 x 平方和直线 y 等于二 x 给出。先把两个表达式相等，解出交点的横坐标是零和二。"),
        ("animation", "在这两个交点之间固定 x。看竖直截线，抛物线在下面，直线在上面。因此内层对 y 积分，范围从 x 平方到二 x，外层对 x 从零积到二。"),
        ("hold", "看清上下两条边界以后，再往下算。"),
        ("board", "对 y 积分时，x 是常数。一个原函数是 x 乘 y，再加上 y 平方的一半。先代入上限二 x，得到四倍的 x 平方；再代入下限 x 平方，得到 x 的三次方加上 x 四次方的一半。"),
        ("explain", "用上限对应的值减去下限对应的值，作差以后再对 x 积分。逐项算完并代入零和二，答案是十五分之五十二。区域内 x 和 y 都非负，最后的正号也符合几何上的判断。"),
    ]),
]


def hearing_targets(text):
    terms = [(t, "pinyin", v) for t, v in PINYIN.items()]
    terms += [(name, "ipa" if name in ("phi", "psi") else "arpabet", phones)
              for _, name, phones in GREEK]
    spans = []
    for term, alphabet, reading in terms:
        pattern = rf"(?<![A-Za-z]){term}(?![A-Za-z])" if term.isascii() else term
        for m in re.finditer(pattern, text):
            spans.append({"text": term, "start": m.start(), "end": m.end(),
                          "alphabet": alphabet, "expected": reading})
    return sorted(spans, key=lambda s: s["start"])


def unit(text):
    return {"spoken_text": text, "hearing_targets": hearing_targets(text)}


def make_manifest():
    short, greek, long = [], [], []
    for row in SHORT_ROWS.splitlines():
        case, source, spoken, criteria = row.split("|")
        anchors = []
        for phrase in criteria.split("/"):
            start = spoken.index(phrase)
            anchors.append({"text": phrase, "start": start, "end": start + len(phrase)})
        short.append({"id": case, "fold": "heldout" if case in HELD_SHORT else "dev",
                      "source": source, "scope_anchors": anchors, **unit(spoken)})
    for symbol, name, _ in GREEK:
        for context, written, spoken in [
            ("name", symbol, name),
            ("index_power", symbol + "₁²", f"{name} 下标一这一项的平方。"),
            ("sentence", f"0 < {symbol} < 1", f"取参数 {name} 严格大于零并且严格小于一。"),
        ]:
            greek.append({"id": f"G-{name}-{context}", "context": context, "symbol": symbol,
                          "fold": "heldout" if name in HELD_GREEK else "dev", "source": written, **unit(spoken)})
    for case, role, fold, source, cues in LONGS:
        long.append({"id": case, "role": role, "fold": fold, "source": source,
                     "target_seconds": [60, 90], "measured_seconds": None,
                     "cues": [{"id": f"{case}-{i:02d}", "visual_action": action, **unit(text)}
                              for i, (action, text) in enumerate(cues, 1)]})
    manifest = {"version": "2026-11-30.1", "status": "frozen_inputs_unscored",
                "references": {"short": "任务书附录 C（展开为可讲的语义句）",
                               "greek": "engine/references/math-lexicon/greek-letters.json",
                               "greek_sha256": "d1afe488d07831401ece7d288ebaaf58331cf3983eed2dfd1a8e5f5fd3c2bd04",
                               "course_readings": "engine/references/math-lexicon/zh-calculus.json",
                               "course_readings_sha256": "459dca766588fa2563bff703c0bcf7ca6adec8ca86b79971d3f5e3428276ae98"},
                "reading_notes": {"曲线": {"standard": "qu1 xian4", "course_override": "qu3 xian4"},
                                  "hearing_targets": "听审目标。供应商支持情况与实际发声另行记录。",
                                  "folds": "仅 dev 用于调参。保留集固定，成对的范围对照留在同一组。",
                                  "hold": "发出观察提示后留观察时间。explain 期间保持画面，口头解释。"},
                "short": short, "greek": greek, "long": long}
    validate(manifest)
    canonical = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    manifest["fixture_sha256"] = hashlib.sha256(canonical.encode()).hexdigest()
    return manifest


def validate(manifest):
    short, greek, long = (manifest[k] for k in ("short", "greek", "long"))
    ids = [c["id"] for c in short + greek + long]
    expected = {f"A{i:02d}" for i in range(1, 13)} | {f"B{i:02d}" for i in range(1, 25)}
    if len(ids) != len(set(ids)) or {c["id"] for c in short} != expected:
        raise ValueError("Missing or duplicate fixture ID")
    if len(greek) != 72 or len({c["symbol"] for c in greek}) != 24:
        raise ValueError("Greek letter coverage changed")
    for symbol, _, _ in GREEK:
        rows = [c for c in greek if c["symbol"] == symbol]
        if {c["context"] for c in rows} != {"index_power", "sentence", "name"} or len({c["fold"] for c in rows}) != 1:
            raise ValueError("Incomplete Greek contexts or split leakage")
        if any(len(row["hearing_targets"]) != 1 for row in rows):
            raise ValueError("Greek case lacks exactly one listening target")
    if len(long) != 3 or {c["role"] for c in long} != {"证明", "概念", "例题"}:
        raise ValueError("Missing continuous explanation")
    for block in long:
        if not {"hold", "board", "explain"} <= {c["visual_action"] for c in block["cues"]}:
            raise ValueError("Missing observation, board, or speech-only cue")
    units = short + greek + [cue for block in long for cue in block["cues"]]
    for case in units:
        for span in case.get("scope_anchors", []) + case["hearing_targets"]:
            if case["spoken_text"][span["start"]:span["end"]] != span["text"]:
                raise ValueError(f"Invalid span in {case['id']}")
    index = {c["id"]: c for c in short}
    for left, right in [("B13", "B14"), ("B15", "B16"), ("B18", "B19")]:
        if index[left]["spoken_text"] == index[right]["spoken_text"] or index[left]["fold"] != index[right]["fold"]:
            raise ValueError("Scope contrast collapsed or leaked")
    anchors = {i: {s["text"] for s in row["scope_anchors"]} for i, row in index.items()}
    required = {"A08": {"上限二 x", "下限 x 平方", "前一个值减去后一个值"},
                "A09": {"十五分之五十二"}, "A12": {"这个和整体开平方"},
                "B17": {"再取相反数", "负 x 整体平方"}, "B21": {"其余自变量固定"},
                "B24": {"前面给定的条件", "收敛到 x"}}
    if any(not tokens <= anchors[i] for i, tokens in required.items()):
        raise ValueError("A critical mathematical object changed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    data = make_manifest()
    if args.output:
        args.output.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for group in ("short", "greek", "long"):
        print(group, len(data[group]), dict(Counter(row["fold"] for row in data[group])))
    print("fixture_sha256", data["fixture_sha256"])
