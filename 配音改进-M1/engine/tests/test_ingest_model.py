import unittest
from pathlib import Path
import tempfile
from unittest.mock import patch
from handwriting_board.model_review import apply_transcription, grounded_blocks, plan_text


class ModelReview(unittest.TestCase):
    def test_visual_candidate_preserves_original_and_requires_review(self):
        page = {"elements":[{"id":"e1","content":"a","confidence":.3,"type":"text"}]}
        row = {"id":"e1","role":"formula","text":"x+y","tex":"x+y","confidence":1,"uncertainties":[]}
        with self.assertRaises(ValueError):
            apply_transcription(page, {"rows":[row, row]})
        self.assertEqual(page["elements"][0]["content"], "a")
        with self.assertRaises(ValueError):
            apply_transcription(page, {"rows":[dict(row, id="e2")]})
        apply_transcription(page, {"rows":[row]})
        e = page["elements"][0]
        self.assertTrue(e["needs_human_review"])
        self.assertEqual(e["baseline_transcription"]["content"], "a")
        self.assertEqual(e["source_tex"], "x+y")

    def test_grounded_plan_rejects_omission_extra_steps_and_unbacked_prose(self):
        first = {"quote":"计算", "role":"title","tex":"","new_page":False}
        second = {"quote":"x 的平方", "role":"formula","tex":"x^2","new_page":True}
        source = "计算\nx 的平方"
        for steps in ([first], [dict(first,quote="证明"),second], [second,first], [first,second,first]):
            with self.assertRaises(ValueError):
                grounded_blocks(source, {"steps":steps})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "math.txt"
            path.write_text(source, encoding="utf8")
            with patch("handwriting_board.model_review._ask", return_value={"steps":[first,second]}):
                pages = plan_text(path, root, [])
            self.assertEqual(len(pages), 2)
            last = pages[1]["elements"][0]
            self.assertTrue(last["needs_human_review"])
            self.assertEqual(last["source_text"], second["quote"])
            self.assertEqual(last["source_tex"], "x^2")
            self.assertEqual(pages[0]["source_file"], path.name)
