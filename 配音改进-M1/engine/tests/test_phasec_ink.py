import copy
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import numpy as np
from PIL import Image

from handwriting_board import render
from handwriting_board.phasec_ink import HANZI_SOURCE, arrival_map, frame_counts, silhouette
from handwriting_board.qa import static_reference, validate_phasec_schedule
from handwriting_board.render_page import PageFrame
from handwriting_board.vector import vectorize, to_svg
from handwriting_board.vector_parser import VectorFallback


class PhaseCInkTests(unittest.TestCase):
    def setUp(self):
        self.element = dict(id="characters",type="text",content="累次积分先后积分",bbox=[10,15,630,100],
                            reading_order=1,style={"writing_mode":"phase_c"},duration=.5)
        self.page = {"canvas":{"width":640,"height":120,"background":"#ffffff"},"elements":[self.element]}
        self.settings = {"fps":25,"mode":"phase_c","pen":False,"hold":.2,"pause":0}

    def test_original_paths_indices_median_transform_and_svg(self):
        strokes = vectorize(self.element)
        directory = Path(render.__file__).with_name("phasec_data")
        count = 0
        for char in self.element["content"]:
            ref = json.loads((directory/(char+".json")).read_text())
            for i,(d,median) in enumerate(zip(ref["strokes"],ref["medians"])):
                s = strokes[count]
                self.assertEqual((s["source"],s["source_stroke_index"],s["outline_svg"]),(HANZI_SOURCE,i,d))
                a,b,c,f,x,y=s["outline_transform"]
                np.testing.assert_allclose(s["points"],[(a*u+c*v+x,b*u+f*v+y) for u,v in median],atol=.00006)
                self.assertEqual(s["depends_on"],[strokes[count-1]["id"]] if count else [])
                count+=1
        self.assertEqual(count,len(strokes))
        svg=ET.fromstring(to_svg(strokes,640,120))
        self.assertEqual([el.get("d") for el in svg],[s["outline_svg"] for s in strokes])
        self.assertTrue(all(el.tag.endswith("path") for el in svg))

    def test_shape_fill_and_median_arc_length(self):
        class Identity:
            size=(120,40)
            point=staticmethod(lambda xy: xy)
        # The right end widens; a constant-width centerline would lose its silhouette.
        s={"outline_svg":"M 4 18 Q 40 16 94 4 L 94 36 L 4 22 Z","outline_transform":[1,0,0,1,0,0]}
        origin,mask=silhouette(s,Identity())
        x,y=origin
        alpha=np.asarray(mask)
        self.assertGreater(alpha[29-y,87-x],245)
        self.assertEqual(alpha[29-y,10-x],0)
        times=arrival_map(mask,origin,[(4,20),(6,20),(24,20),(94,20)])
        self.assertAlmostEqual(float(times[20-y,49-x]),45.5/90,places=5)
        areas=[((alpha>128)&(times<=f)).sum() for f in (.2,.45,.75,1)]
        self.assertTrue(all(a<b for a,b in zip(areas,areas[1:])))
        self.assertEqual(areas[-1],(alpha>128).sum())

    def test_all_strokes_appear_on_shared_clock(self):
        self.element.update(content="先",bbox=[10,15,130,105])
        formula=dict(self.element,id="math",type="math",content=r"\int",source_tex=r"\int",
                     bbox=[145,12,190,109],reading_order=2)
        self.page["elements"].append(formula)
        frames=[]
        with patch.object(render,"frame_size",return_value=(640,120)):
            log=render.animate_page(".",self.page,self.settings,"preview",lambda im:frames.append(im.copy()))
        events=log["elements"]
        self.assertEqual(events[0]["end_frame"],events[1]["start_frame"])
        issues=[]
        for el,event in zip(self.page["elements"],events):
            validate_phasec_schedule(el,event,self.settings,issues)
            for rec in event["stroke_schedule"]:
                a,b=rec["start_frame"],rec["end_frame"]
                self.assertGreaterEqual(b-a,3)
                self.assertGreater(np.abs(frames[b-1].astype(int)-frames[a-1]).sum(),0)
                self.assertGreater(np.abs(frames[b-1].astype(int)-frames[a]).sum(),0)
        self.assertFalse(issues)
        frame=PageFrame(self.page,".",(640,120),self.settings)
        np.testing.assert_array_equal(frames[-1],static_reference(frame))
        bad=copy.deepcopy(events[0])
        bad["stroke_schedule"][0]["end_frame"]-=1
        validate_phasec_schedule(self.element,bad,self.settings,issues)
        self.assertTrue(issues)

    def test_question_is_complete_at_entry_and_solution_follows_its_original_clock(self):
        question = dict(self.element, content="先", bbox=[10,15,130,105])
        answer = dict(question, id="answer", content="后", bbox=[145,15,265,105], reading_order=2)
        self.page["elements"] = [question, answer]

        def draw():
            frames = []
            with patch.object(render, "frame_size", return_value=(320,60)):
                log = render.animate_page(".", self.page, self.settings, "preview",
                                          lambda im: frames.append(im.copy()))
            return frames, log["elements"]

        original, old = draw()
        question["style"] = dict(question["style"], display_on_entry=True)
        frames, new = draw()
        self.assertEqual(new[0]["start_frame"], 0)
        self.assertEqual(new[0]["end_frame"], 0)
        self.assertEqual(new[0]["stroke_schedule"], [])
        self.assertGreater(new[0]["stroke_count"], 0)
        np.testing.assert_array_equal(frames[0], original[old[1]["start_frame"]-1])
        old_answer = original[old[1]["start_frame"]:]
        new_answer = frames[new[1]["start_frame"]:]
        self.assertEqual(len(old_answer), len(new_answer))
        for a, b in zip(old_answer, new_answer):
            np.testing.assert_array_equal(a, b)

    def test_strict_layout_and_minimum_budget(self):
        self.assertEqual(sum(frame_counts([{"duration":1},{"duration":6}],57)),57)
        with self.assertRaises(VectorFallback):
            vectorize(dict(self.element,content="累",inline_runs=[{"start":0,"end":1,"text":"分","kind":"text"}]))
        with self.assertRaises(VectorFallback):
            vectorize(dict(self.element,content="🚀"))
        self.page["canvas"]["panels"]=[{"bbox":[50,10,150,70],"color":"#eeeeff"}]
        frame=PageFrame(self.page,".",(640,120),self.settings)
        px,py=map(round,frame.point((100,40)))
        self.assertEqual(frame.blank[py,px].tolist(),[238,238,255])

    def test_compressed_rows_preserve_long_gestures_and_legacy_paper(self):
        strokes=[{"duration":v} for v in (1,2,10)]
        self.assertEqual(frame_counts(strokes,2),[3,3,7])
        self.assertEqual(frame_counts(strokes,9),[3,3,7])
        self.assertEqual(frame_counts(strokes,17),[4,4,9])
        self.page["canvas"]["panels"]=[{"bbox":[50,10,150,70],"color":"#eeeeff"}]
        frame=PageFrame(self.page,".",(640,120),{"mode":"auto"})
        self.assertTrue((frame.blank==255).all())

    def test_teaching_weight_respects_median_and_increases_ink(self):
        element=dict(self.element,content="累",bbox=[24,15,124,112])
        frame=PageFrame(self.page,".",(640,120),self.settings)
        normal=np.full((120,640),255,np.uint8)
        bold=normal.copy()
        for stroke in vectorize(element):
            masks=[]
            for variant,canvas in ((None,normal),("teaching",bold)):
                (x,y),mask=silhouette(stroke,frame,variant)
                roi=canvas[y:y+mask.height,x:x+mask.width]
                np.minimum(roi,255-np.asarray(mask),out=roi)
                masks.append(np.asarray(mask).sum())
            self.assertGreater(masks[1],masks[0])
        darkness_normal=float((255-normal).sum())
        ratio=float((255-bold).sum())/darkness_normal
        self.assertGreater(ratio,1.06)
        self.assertLess(ratio,1.50)
        self.assertEqual((normal<20).sum(),((bold<20) & (normal<20)).sum())

    def test_teaching_pace_preserves_inline_and_display_formula_budgets(self):
        from handwriting_board.phasec_ink import brisk_frame_budgets, standard_frame_budgets
        formula=dict(self.element,id="f",type="math",content=r"\int_a^b",bbox=[20,12,160,99])
        text=dict(self.element,id="t",content="积分 x",inline_runs=[
            dict(start=0,end=3,kind="text",text="积分 "),
            dict(start=3,end=4,kind="math",text="x",source_tex="x")])
        for element in (formula,text):
            original=vectorize(element)
            ref={"bbox":element["bbox"],"style":element["style"]}
            modified=dict(element,bbox=[25,15,510,115],phasec_timing_reference=ref,
                          style=dict(element["style"],phasec_pen="teaching",phasec_pace="brisk_text",
                                     script_scale=.8,symbol_style="teaching"))
            changed=vectorize(modified)
            baseline=frame_counts(original,24)
            actual=standard_frame_budgets(modified,changed,24,self.settings)
            self.assertEqual(actual,baseline)
            new=brisk_frame_budgets(modified,changed,actual,self.settings)
            for i,stroke in enumerate(changed):
                if element["type"]=="math" or "/run3/" in stroke["object_id"]:
                    self.assertEqual(new[i],baseline[i])
            if element["type"]=="text":
                self.assertLess(sum(new)/sum(baseline),.82)
                self.assertGreaterEqual(min(new),2)


if __name__=="__main__":
    unittest.main()
