import json
from pathlib import Path
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw

from handwriting_board import render as compositor
from handwriting_board.qa import qa
from handwriting_board.render_page import flat_background, schedule_strokes, stroke_prefix


class Geometry(unittest.TestCase):
    def test_distance_not_vertex_count(self):
        self.assertEqual(stroke_prefix([(0,0),(9,0),(9,1)],.5)[-1],(5,0))

    def test_prerequisite_cycle_fails(self):
        with self.assertRaises(ValueError):
            schedule_strokes([{"id":"a","depends_on":["b"]},{"id":"b","depends_on":["a"]}])
        self.assertEqual([s["id"] for s in schedule_strokes(
            [{"id":"b","depends_on":["a"]},{"id":"a"}])],["a","b"])

    def test_blank_panel(self):
        source = np.full((100,200,3),255,np.uint8)
        source[20:80,25:175] = [239,240,244]
        clean = source.copy()
        source[45:50,40:160] = 0
        self.assertTrue(np.array_equal(flat_background(source)[48,49],clean[48,49]))


class Movies(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.path = self.root/"project.yaml"
        self.config = {"settings":{"speed":3,"fps":10,"hold":.4,"pause":.1,"mode":"page_reveal"},
                       "pages":[],"groups":[]}
        self.pages = []
        for i in range(4):
            im = Image.new("RGB",(160,90),"white")
            draw = ImageDraw.Draw(im)
            box = [22+i*13,21+i*8,74+i*13,35+i*8]
            draw.rectangle(box,fill=(18,33,59))
            name = f"input-{i}.png"
            im.save(self.root/name)
            e = {"id":"line","bbox":[box[0]-2,box[1]-2,box[2]+3,box[3]+3],"type":"text",
                 "content":"original","source_region":box,"reading_order":1,"animation_level":"page_reveal",
                 "duration":.6,"confidence":1}
            page = {"page_id":f"page-{i}","source_file":name,"source_type":"image","source_image":name,
                    "elements":[e],"canvas":{"width":160,"height":90,"background":"white"}}
            self.pages.append(page)
            ir = f"page-{i}.json"
            (self.root/ir).write_text(json.dumps(page))
            self.config["pages"].append(ir)
        self.config["groups"] = [{"pages":[0,1],"filename":"formula.mp4"},
                                 {"pages":[2,3],"filename":"example.mp4"}]
        self.path.write_text(json.dumps(self.config))

    def tearDown(self):
        self.temp.cleanup()

    def test_logical_writing_holds_and_full_ink(self):
        self.config["settings"]["speed"] = 1.
        frames = []
        with patch.object(compositor,"frame_size",return_value=(320,180)):
            log = compositor.animate_page(self.root,self.pages[0],self.config["settings"],"final",
                                          lambda a: frames.append(a.copy()))
        self.assertEqual(len(frames),log["frames"])
        self.assertEqual(frames[0].min(),255)
        event = log["elements"][0]
        part = frames[(event["start_frame"]+event["end_frame"])//2]
        self.assertLess((part<80).sum(),(frames[-1]<80).sum())
        self.assertGreater((part<80).sum(),0)
        self.assertTrue(np.array_equal(frames[log["hold_start"]], frames[-1]))

    def test_persistent_vectors_and_embedded_figure(self):
        page = self.pages[0].copy()
        page.pop("source_image")
        page["elements"] = [
            {"id":"eq","type":"math","content":"=","source_tex":"=","bbox":[10,5,80,20],
             "reading_order":1,"animation_level":"stroke_template","duration":1,
             "strokes":[{"id":f"s{i}","source":"symbol_template","width":2,"color":"#102030",
                         "points":[[12,y],[70,y]],"animation_level":"stroke_template",
                         "duration":.3,"depends_on":["s0"] if i else []} for i,y in enumerate((9,16))]},
            {"id":"fig","type":"image","asset_path":"input-1.png","bbox":[82,38,154,82],
             "content":"figure","reading_order":2,"animation_level":"page_reveal","duration":.4}]
        settings = dict(self.config["settings"], mode="auto",speed=1,pen=True)
        frames = []
        with patch.object(compositor,"frame_size",return_value=(320,180)):
            log = compositor.animate_page(self.root,page,settings,"final",lambda a:frames.append(a.copy()))
        self.assertEqual(log["elements"][0]["stroke_levels"],{"stroke_template":2})
        self.assertEqual(log["elements"][1]["provenance"][0]["source"],"embedded_image_reveal")
        eq = log["elements"][0]
        for row,col in ((19,63),(34,63)):
            self.assertLess(int(frames[-1][row,col].min()),100)
        self.assertGreater((frames[(eq["start_frame"]+eq["end_frame"])//2][:,:,0]<80).sum(),0)

    def test_requires_approval(self):
        self.pages[1]["elements"][0]["needs_human_review"] = True
        with patch.object(compositor,"frame_size",return_value=(320,180)), self.assertRaises(ValueError):
            compositor.animate_page(self.root,self.pages[1],self.config["settings"],"preview",lambda a: None)

    @unittest.skipUnless(shutil.which(os.getenv("FFMPEG","ffmpeg")) and
                         shutil.which(os.getenv("FFPROBE","ffprobe")), "requires FFmpeg and ffprobe")
    def test_encode_decode_group_order_and_corruption_detection(self):
        with patch.object(compositor,"frame_size",return_value=(320,180)), \
             patch("handwriting_board.qa.frame_size",return_value=(320,180)):
            compositor.render(self.path, "preview")
            movies = compositor.render(self.path, "final")
            self.assertEqual([p.name for p in movies], ["formula.mp4","example.mp4"])
            result = qa(self.path)
            self.assertTrue(result["passed"],str(result["errors"]))
            self.assertTrue((self.root/"preview"/"contact_sheet.png").exists())
            shutil.copyfile(movies[0],movies[1])
            self.assertFalse(qa(self.path)["passed"])


if __name__ == "__main__":
    unittest.main()
