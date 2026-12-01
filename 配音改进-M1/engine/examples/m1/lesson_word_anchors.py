"""Acoustic targets for selected mathematical objects in the revised two-page lesson."""

# Auditable indices in the original 30 cue bindings; phrases use the exact
# revised script. These targets do not modify the spoken text or the PCM.
WORDS = {
    "p1_01": [(0,"累次积分")],
    "p1_02": [(6,"二重积分"),(14,"定积分")],
    "p1_03": [(4,"积分区域"),(9,"不等式")],
    "p1_04": [(2,"y"),(5,"x")],
    "p1_06": [(0,"a"),(2,"x，"),(4,"b")],
    "p1_07": [(0,"phi 一"),(8,"phi 二")],
    "p1_08": [(4,"x 型区域")],
    "p1_09": [(10,"phi 一"),(21,"phi 二")],
    "p1_10": [(2,"y 积分"),(11,"a 到 b")],
    "p1_12": [(0,"外层的积分号"),(1,"a 到 b"),(2,"b")],
    "p1_13": [(1,"phi 一"),(6,"phi 二")],
    "p1_16": [(3,"微分 d x"),(5,"内层积分"),(6,"phi 一"),(11,"phi 二")],
    "p3_02": [(7,"x 加 y")],
    "p3_03": [(6,"y 等于 x 平方"),(11,"y 等于二 x")],
    "p3_04": [(4,"y，"),(7,"x。")],
    "p3_05": [(9,"x 平方等于二 x"),(19,"零或二")],
    "p3_07": [(9,"零和二")],
    "p3_08": [(0,"x 平方")],
    "p3_09": [(0,"因此"),(15,"x 加 y")],
    "p3_11": [(0,"x 乘 y"),(3,"y 平方的一半")],
    "p3_12": [(1,"下限 x 平方"),(3,"上限二 x")],
    "p3_13": [(5,"四倍的 x 平方"),(9,"x 的三次方")],
    "p3_14": [(1,"十五分之五十二")],
}


def refine_steps(row, text, steps):
    result = []
    for step in steps:
        indices = step["binding_indices"]
        lo,hi = step["spoken_span"]
        splits = {indices[0]:(lo, hi)}
        for idx, name in WORDS.get(row["id"], []):
            if idx not in indices:
                continue
            full_hi = hi
            while full_hi<len(text) and text[full_hi] in "，。？！":
                full_hi += 1
            at = text.index(name, lo, full_hi)
            splits[idx] = (at, at+len(name.rstrip("，。？！")))
        ordered = sorted(splits)
        for n, idx in enumerate(ordered):
            at,end=splits[idx]
            last=ordered[n+1] if n+1<len(ordered) else indices[-1]+1
            if n+1<len(ordered):
                end = min(end,splits[last][0])
            if at>=end:
                raise ValueError(f"{row['id']}: coincident speech checkpoints for different objects")
            bs=list(range(idx,last))
            result.append(dict(board_text="".join(row["bindings"][i]["semantic"] for i in bs),
                               anchor_text=text[at:end], spoken_span=[at,end], binding_indices=bs))
    return result
