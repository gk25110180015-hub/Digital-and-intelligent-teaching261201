from pathlib import Path
import json
import unittest

from handwriting_board.prepare_sample_registration import unique_alignment


class RegisteredHanzi(unittest.TestCase):
    def test_ambiguous_repetitions_are_excluded(self):
        self.assertEqual(unique_alignment("甲甲乙","甲乙"), [(2,1)])
        self.assertEqual(unique_alignment("甲甲乙","甲甲乙"),[(0,0),(1,1),(2,2)])

    def test_registered_separation_and_coverage(self):
        package = Path(__file__).resolve().parents[1] / "handwriting_board"
        samples = json.loads((package/"sample_integrals.json").read_text(encoding="utf8"))
        registered = json.loads((package/"sample_registration.json").read_text(encoding="utf8"))
        self.assertEqual(set(samples),set(registered))
        for digest, rows in registered.items():
            for eid, chars in rows.items():
                block = samples[digest]["blocks"][int(eid[1:])-1]
                left,top,right,bottom = block["bbox"]
                remaining = block["content"]
                for char,(x,y,end_x,end_y) in chars:
                    self.assertIn(char,remaining)
                    remaining = remaining.split(char,1)[1]
                    self.assertTrue(left <= x < end_x <= right and top <= y < end_y <= bottom)
                    left = end_x
                    medians = json.loads((package/"hanzi_data"/(char+".json")).read_text(encoding="utf8"))["medians"]
                    self.assertTrue(all(len(stroke)>1 for stroke in medians))
