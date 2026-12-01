import json
from pathlib import Path
import tempfile
import unittest

from handwriting_board.pipeline import create_project, approve, validate_project, render_project
from handwriting_board.source_motion import source_time_map
from handwriting_board.storage import read, save
from PIL import Image
import numpy as np


class ProjectTests(unittest.TestCase):
    def test_approval_is_bound_to_reviewed_content(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            src=root/"lecture.txt"
            src.write_text("求积分。")
            project=create_project([src],root/"work")
            self.assertTrue(validate_project(project))
            with self.assertRaises(ValueError):
                render_project(project)
            approve(project,["all"])
            self.assertFalse(validate_project(project))
            file=project.parent/"ir/01.json"
            page=read(file)
            page["elements"][0]["content"]+="改"
            save(file,page)
            self.assertTrue(validate_project(project))

    def test_failed_plan_does_not_publish_partial_project(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            p=root/"in.md"
            p.write_text("# 数学")
            with self.assertRaises(ValueError):
                create_project([p],root/"bad",grouping=[[0,0]])
            self.assertFalse((root/"bad/project.yaml").exists())

    def test_hanzi_medians_progress_on_source_pixels(self):
        image=np.full((64,64,3),255,dtype=np.uint8)
        image[8:54,28:33]=35
        e=dict(id="a",bbox=[0,0,64,64],content="一")
        times,records=source_time_map({"sample_index":1},e,image)
        self.assertTrue(records)
        self.assertEqual(records[0]["source"],"registered_hanzi_median")
        self.assertTrue(np.isfinite(times).all())
        self.assertGreater(times.max()-times.min(),0)
