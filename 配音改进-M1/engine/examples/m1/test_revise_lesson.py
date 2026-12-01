"""Run from engine/: PYTHONPATH=. python -m unittest examples.m1.test_revise_lesson"""

from pathlib import Path
import os
from tempfile import TemporaryDirectory
import unittest

from examples.m1.revise_lesson import SCRIPT, compile_steps, read_json, revise
from handwriting_board.native_sentence import compile_request
from handwriting_board.semantic_timing import check_observation, validate_steps


class RevisedLessonTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        archived = Path(__file__).resolve().parents[3] / "archive/current/pages"
        source = Path(os.environ.get("BOARD_REVIEWED_PROJECT", archived))
        if not (source / "narration/plan.json").is_file():
            raise unittest.SkipTest("Reviewed four-page project not present")
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.output = Path(temp.name) / "lesson"
        cls.report = revise(source, cls.output)
        cls.rows = read_json(cls.output / "narration/plan.json")["utterances"]

    def test_every_step_covers_current_writing_in_order(self):
        self.assertEqual(len(self.rows), 32)
        self.assertEqual(self.report["stroke_counts"], {"page_01": 762, "page_03": 479})
        self.assertEqual(self.report["exact_integral"], "52/15")
        self.assertEqual(len([u for u in self.rows if u["bindings"]]), 30)
        config = read_json(self.output / "project.yaml")
        self.assertEqual(config["settings"]["fps"], 50)
        self.assertEqual(config["settings"]["phase_c_min_stroke_frames"], 2)
        for u in self.rows:
            for step in validate_steps(u):
                glyphs = "".join(u["bindings"][i]["semantic"] for i in step["binding_indices"])
                self.assertEqual(step["board_text"], glyphs)
        source = next(u for u in self.rows if u["id"] == "p3_07")
        with self.assertRaises(ValueError):
            compile_steps(source, [("wrong formula", "测试。")])

    def test_observation_uses_previously_written_objects(self):
        config = read_json(self.output / "project.yaml")
        observations = 0
        for page_path in config["pages"]:
            page = read_json(self.output / page_path)
            items = {(e["id"], s["id"]): (e, s, 2) for e in page["elements"] for s in e["strokes"]}
            completed = {}
            for row in self.rows:
                if row["page_id"] != page["page_id"]:
                    continue
                if row.get("visual_policy") == "observe":
                    self.assertTrue(row["visible_refs"])
                    check_observation(row, items, completed, 0, 24000, 24000, 50)
                    with self.assertRaises(ValueError):
                        check_observation(row, items, {}, 0, 24000, 24000, 50)
                    observations += 1
                for b in row["bindings"]:
                    for sid in b["stroke_ids"]:
                        completed[b["element_id"], sid] = 1
        self.assertEqual(observations, 2)

    def test_native_compilers_cover_pronunciation_and_abbreviations(self):
        for provider in ("doubao", "qwen"):
            found = {"phi": 0, "累次积分": 0}
            for row in self.rows:
                self.assertNotIn("下标", row["spoken_text"])
                request, _, rules = compile_request(row, provider, None, "+0%")
                for term in found:
                    applied = [rule for rule in rules if rule["text"] == term]
                    if term == "phi" and "reading_evidence" in request:
                        trace = request["reading_evidence"]
                        self.assertEqual(trace["decisions"][0]["phonemes"], "faɪ")
                        self.assertIn(trace["decisions"][0]["guide"], request["body"]["voice_settings"]["instructions"])
                        applied = [s for s in trace["query_spans"] if s["letter"] == "phi"]
                    self.assertEqual(len(applied), row["spoken_text"].count(term), row["id"])
                    found[term] += len(applied)
                    for rule in applied:
                        self.assertEqual(row["spoken_text"][rule["start"]:rule["end"]], term)
                        if term == "累次积分":
                            self.assertEqual((rule["kind"], rule["value"]), ("pinyin", "lei3 ci4 ji1 fen1"))
            self.assertEqual(found, {"phi": 8, "累次积分": 2})
        by_id = {row["id"]: row for row in self.rows}
        self.assertIn("减去代入下限所得的整个值", by_id["p3_12_observe"]["spoken_text"])
        self.assertIn("十五分之五十二", by_id["p3_14"]["spoken_text"])


if __name__ == "__main__":
    unittest.main()
