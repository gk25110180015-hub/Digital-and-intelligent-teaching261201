"""Unblind returned listener forms; blank templates do not count as observations."""
import argparse
from collections import Counter, defaultdict
import csv
import itertools
import json
from pathlib import Path
from statistics import mean

from build_blind import CASES, read_json


ROLE = {"T1": "数学教师", "T2": "数学教师", "S1": "学生", "S2": "学生", "S3": "学生"}
SCORES = ("自然度1至5", "连贯性1至5", "节奏1至5")
NOTES = ("关键误读或数学错误及时间点", "妨碍理解的停顿或接缝", "其他意见")


def read_forms(files, columns):
    for path in files:
        with path.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            if not set(columns) <= set(reader.fieldnames or []):
                raise ValueError(f"Unexpected headers in {path}")
            for row in reader:
                yield {k: (row[k] or "").strip() for k in columns}


def unique_insert(table, key, data):
    if key in table:
        raise ValueError(f"Duplicate filled response for {key}")
    table[key] = data


def summarize(key_file, rating_files, preference_files):
    key = read_json(key_file)
    if key["status"] != "awaiting_human_listeners":
        raise ValueError("Cannot score baseline-only or unrecognized package")
    layouts = {CASES[case]: codes for case,codes in key["code_to_arm"].items()}
    records, pairs = {}, {}
    dimensions = defaultdict(list)
    votes = defaultdict(Counter)
    for row in read_forms(rating_files, ("听者", "材料", "代码", *SCORES, *NOTES)):
        if not any(row[k] for k in (*SCORES, *NOTES)):
            continue
        who, case, code = (row[k] for k in ("听者", "材料", "代码"))
        role, arm = ROLE[who], layouts[case][code]
        if not all(row[k] in "12345" and len(row[k]) == 1 for k in SCORES):
            raise ValueError(f"Expected all three scores from 1 to 5: {who}/{case}/{code}")
        scores = {k:int(row[k]) for k in SCORES}
        record = {"听者":who,"群体":role,"材料":case,"代码":code,"路线":arm, **scores,
                  **{k:row[k] for k in NOTES if row[k]}}
        unique_insert(records, (who,case,code), record)
        for k,v in scores.items():
            dimensions[role, case, arm, k].append(v)
    for row in read_forms(preference_files, ("听者","材料","候选一","候选二","偏好代码或平局","理由")):
        chosen = row["偏好代码或平局"]
        if not chosen and not row["理由"]:
            continue
        who, case, left, right = (row[k] for k in ("听者","材料","候选一","候选二"))
        role, codes = ROLE[who], layouts[case]
        if left == right or not {left,right} <= set(codes) or chosen not in (left,right,"平局"):
            raise ValueError(f"Invalid preference: {who}/{case}/{left}/{right}")
        pair = tuple(sorted((codes[left], codes[right])))
        vote = "平局" if chosen == "平局" else codes[chosen]
        unique_insert(pairs, (who,case,pair), {"听者":who,"群体":role,"材料":case,
                      "两条路线":pair,"偏好":vote,"理由":row["理由"]})
        votes[role,case,pair][vote] += 1
    expected_scores = len(ROLE)*sum(map(len,layouts.values()))
    expected_pairs = len(ROLE)*sum(len(list(itertools.combinations(codes,2))) for codes in layouts.values())
    complete = len(records) == expected_scores and len(pairs) == expected_pairs
    return {
        "回收状态": "已收齐" if complete else ("部分回收" if records or pairs else "待人工听评"),
        "评分记录": [len(records), expected_scores], "偏好记录": [len(pairs), expected_pairs],
        "个人评分":list(records.values()), "个人偏好":list(pairs.values()),
        "群体分数":[{"群体":r,"材料":c,"路线":a,"指标":k,"均值":round(mean(vals),3),"人数":len(vals)}
                    for (r,c,a,k), vals in sorted(dimensions.items())],
        "两两偏好":[{"群体":r,"材料":c,"两条路线":p,"票数":v} for (r,c,p),v in sorted(votes.items())]
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--ratings", type=Path, nargs="+", required=True)
    parser.add_argument("--preferences", type=Path, nargs="+", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = summarize(args.key, args.ratings, args.preferences)
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(report, out, ensure_ascii=False, indent=2)
        out.write("\n")
