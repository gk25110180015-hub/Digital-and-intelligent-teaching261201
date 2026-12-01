import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest

from handwriting_board.phasec_project import (
    PILOT_HANZI, PILOT_TEX, build_pages, build_pilot, inline_runs, to_phasec_page,
)
from handwriting_board.ingest_raster import image_page
from handwriting_board.vector import vectorize
from handwriting_board.vector_parser import parse_math
from handwriting_board.math_audit import reference_check


def fixture_folder():
    base = Path(__file__).resolve().parents[1]
    candidates = [base/"sample-input", base.parent/"生成视频的原始图片素材"]
    if os.environ.get("BOARD_SAMPLE_DIR"):
        candidates.insert(0, Path(os.environ["BOARD_SAMPLE_DIR"]))
    return next((p for p in candidates if p.is_dir()), None)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


class PhaseCProjectTests(unittest.TestCase):
    def test_inline_math_run_is_structured_and_exact(self):
        sentence = "固定 x 后，y 从下边界 φ₁(x) 变化到上边界 φ₂(x)，先对 y 积分。"
        runs = inline_runs(sentence)
        self.assertEqual("".join(r["text"] for r in runs), sentence)
        self.assertTrue(all(sentence[r["start"]:r["end"]] == r["text"] for r in runs))
        tex = [r["source_tex"] for r in runs if r["kind"] == "math"]
        self.assertEqual(["x", "y", r"\varphi _{1}(x)", r"\varphi _{2}(x)", "y"], tex)
        for run in inline_runs("令 y = x²， D = [a,b] × [c,d]。"):
            if run["kind"] == "math":
                tree = parse_math(run["source_tex"])
                self.assertIn("script" if "²" in run["text"] else "×", repr(tree))

    def test_source_registration_matches_all_41_rows(self):
        folder = fixture_folder()
        if folder is None:
            self.skipTest("set BOARD_SAMPLE_DIR to the four original images")
        package = Path(__file__).resolve().parents[1]/"handwriting_board"
        catalogue = read(package/"sample_integrals.json")
        hanzi_count = 0
        row_count = 0
        seen = set()
        for f in folder.rglob("*.png"):
            digest = hashlib.sha256(f.read_bytes()).hexdigest()
            if digest not in catalogue:
                continue
            before = image_page(f, folder)
            after = to_phasec_page(before, folder)
            seen.add(digest)
            self.assertIn("source_image", before)
            self.assertNotIn("source_image", after)
            self.assertEqual(after["reference_image"], before["source_image"])
            self.assertEqual(after["source_sha256"], digest)
            self.assertEqual(after["phase_c_role"], "pages")
            self.assertEqual(after["canvas"]["panels"][0]["color"], "#f6f8fb")
            for e, block in zip(after["elements"], catalogue[digest]["blocks"]):
                self.assertEqual(e["bbox"], block["bbox"])
                self.assertEqual(e["content"], block["content"])
                self.assertEqual(e["style"]["writing_mode"], "phase_c")
                row_count += 1
                if e["type"] == "text":
                    self.assertEqual("".join(r["text"] for r in e["inline_runs"]), e["content"])
                    chars = e["source_hanzi_boxes"]
                    self.assertTrue(all(e["content"][c["offset"]] == c["character"] for c in chars))
                    hanzi_count += len(chars)
                else:
                    self.assertEqual(e["source_tex"], block["content"])
            before["elements"][0]["content"] += "？"
            with self.assertRaisesRegex(ValueError, "不一致"):
                to_phasec_page(before, folder)
        self.assertEqual(seen, set(catalogue))
        self.assertEqual((row_count, hanzi_count), (41, 253))

    def test_teaching_layout_enlarges_all_equations_preserving_the_source(self):
        folder = fixture_folder()
        if folder is None:
            self.skipTest("set BOARD_SAMPLE_DIR to the four original images")
        catalog = read(Path(__file__).resolve().parents[1]/"handwriting_board"/"sample_integrals.json")

        def math_bounds(strokes):
            pts = [p for s in strokes for p in s["points"]]
            xs, ys = zip(*pts)
            return max(xs) - min(xs), min(ys), max(ys)

        equations = 0
        for image in folder.rglob("*.png"):
            digest = hashlib.sha256(image.read_bytes()).hexdigest()
            if digest not in catalog:
                continue
            source = image_page(image, folder)
            original = to_phasec_page(source, folder)
            teaching = to_phasec_page(source, folder, "teaching")
            self.assertEqual(reference_check(teaching, catalog[digest])[1], [])
            end_y = 0
            for before, after in zip(original["elements"], teaching["elements"]):
                x, y, r, b = after["bbox"]
                self.assertLessEqual(end_y, y)
                self.assertTrue(0 <= x < r <= teaching["canvas"]["width"])
                self.assertTrue(0 < b <= teaching["canvas"]["height"])
                end_y = b
                self.assertEqual(after["source_region"], before["bbox"])
                self.assertEqual(after["phasec_timing_reference"],
                                 {"bbox":before["bbox"], "style":before["style"]})
                self.assertNotIn("phasec_pen", before["style"])
                self.assertEqual(after["style"]["phasec_pen"], "teaching")
                self.assertEqual(after["style"]["symbol_style"], "teaching")
                if before["type"] == "text":
                    self.assertEqual(after["style"]["phasec_pace"], "brisk_text")
                    continue
                self.assertNotIn("phasec_pace", after["style"])
                self.assertEqual(after["style"]["script_scale"], .8)
                rows = vectorize(after)
                old_width, old_top, old_bottom = math_bounds(vectorize(before))
                new_width, new_top, new_bottom = math_bounds(rows)
                self.assertGreater(new_width, old_width*1.20)
                self.assertGreater(new_bottom-new_top, (old_bottom-old_top)*1.30)
                if after["semantic_role"] == "derivation":
                    equals = next(s for s in rows if s["semantic"] == "=")
                    self.assertAlmostEqual(equals["points"][0][0], 525., places=3)
                equations += 1
            # The display box can differ only by the enumerated preset, while
            # the source-region hash binding always uses the original crop.
            row = teaching["elements"][0]
            row["bbox"][0] += 1
            self.assertTrue(reference_check(teaching, catalog[digest])[1])
            row["bbox"][0] -= 1
            row["source_region"][0] += 1
            self.assertTrue(reference_check(teaching, catalog[digest])[1])
        self.assertEqual(equations, 14)

    def test_plan_modes_pilot_and_grouped_pages(self):
        folder = fixture_folder()
        if folder is None:
            self.skipTest("set BOARD_SAMPLE_DIR to the four original images")
        with tempfile.TemporaryDirectory() as d:
            pilot = build_pilot(Path(d)/"pilot")
            c = read(pilot)
            page = read(pilot.parent/c["pages"][0])
            self.assertEqual(c["settings"]["mode"], "phase_c")
            self.assertEqual(page["phase_c_role"], "pilot")
            self.assertTrue(c["settings"]["pen"])
            self.assertEqual([e["content"] for e in page["elements"]], [PILOT_HANZI, PILOT_TEX])
            self.assertEqual(page["elements"][1]["bbox"], [270,625,1650,830])
            revised = build_pilot(Path(d)/"pilot-teaching", "teaching")
            amended = read(revised.parent/read(revised)["pages"][0])
            self.assertEqual(amended["presentation"], "teaching")
            for before, after in zip(page["elements"], amended["elements"]):
                self.assertEqual(after["phasec_timing_reference"]["bbox"], before["bbox"])
                self.assertEqual(after["duration"], before["duration"])
            full = build_pages([folder], Path(d)/"full", "teaching")
            c = read(full)
            self.assertEqual([g["pages"] for g in c["groups"]], [[0,1],[2,3]])
            for n, ref in enumerate(c["pages"], 1):
                page = read(full.parent/ref)
                self.assertEqual(page["sample_index"], n)
                self.assertEqual(page["presentation"], "teaching")
                self.assertNotIn("source_image", page)


if __name__ == "__main__":
    unittest.main()
