import importlib.util
import json
import math
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from handwriting_board.vector import VectorFallback, parse_math, sample_stroke, to_svg, vectorize

def math_element(tex, **style):
    return dict(id="formula",type="math",source_tex=tex,bbox=[12,35,912,210],style=style)

class VectorEngineTests(unittest.TestCase):
    def test_integral_script_identity_and_order(self):
        strokes = vectorize(math_element(r"\int_0^2(x+y)"))
        order = [s["object_id"] for s in strokes]
        self.assertLess(order.index("formula/0/base"),order.index("formula/0/sub"))
        self.assertLess(order.index("formula/0/sub"),order.index("formula/0/sup"))
        self.assertLess(max(s["start"][1] for s in strokes if "/sup" in s["object_id"]),
                        min(s["start"][1] for s in strokes if "/sub" in s["object_id"]))

    def test_fraction_and_radical(self):
        strokes = vectorize(math_element(r"\frac{52}{15}=\sqrt[2]{x^2+y^2}"))
        roles = [s["semantic"] for s in strokes]
        self.assertEqual(roles[:5],["5","2","1","5","fraction_bar"])
        sign = next(s for s in strokes if s["semantic"]=="radical")
        inner = [xy for s in strokes if "/radicand" in s["object_id"] for xy in s["points"]]
        self.assertGreater(sign["end"][0],max(x for x,y in inner))
        self.assertLess(sign["end"][1],min(y for x,y in inner))
        self.assertEqual(vectorize(math_element(r"\frac12",fraction_order="bar_first"))[0]["semantic"],"fraction_bar")

    def test_aligned_and_matrix_schedule(self):
        strokes = vectorize(math_element(r"\begin{aligned}x&=2\\x+y&=4\end{aligned}"))
        starts = [s["start"][0] for s in strokes if s["semantic"]=="="]
        self.assertAlmostEqual(max(starts),min(starts))
        matrix = vectorize(math_element(r"\begin{bmatrix}1&2\\3&4\end{bmatrix}",matrix_order="column",matrix_brackets="first"))
        distinct = list(dict.fromkeys(s["semantic"] for s in matrix))
        self.assertEqual(distinct,["[","]","1","3","2","4"])

    def test_arc_length_bounds_dependency_and_svg(self):
        strokes = vectorize(math_element(r"\iint_{0}^{4}\left[\frac{x^2}2\right]"))
        for i,s in enumerate(strokes):
            self.assertEqual(s["depends_on"],[strokes[i-1]["id"]] if i else [])
            self.assertGreater(s["duration"],0)
            for x,y in s["points"]:
                self.assertTrue(12<=x<=912 and 35<=y<=210)
            p = sample_stroke(s,.60)
            self.assertAlmostEqual(sum(math.dist(a,b) for a,b in zip(p,p[1:])),s["length"]*.60,places=3)
        root = ET.fromstring(to_svg(strokes,1000,250))
        self.assertEqual(len(root),len(strokes))
        self.assertEqual(len(set(s["id"] for s in strokes)),len(strokes))

    def test_unsupported_preserves_source(self):
        source = r"1+\opaque{ab}"
        with self.assertRaises(VectorFallback) as context:
            vectorize(math_element(source))
        self.assertIn(source,str(context.exception))
        for invalid in ("{x", "y}", "_x","x__2",r"\sqrt{"):
            with self.assertRaises(VectorFallback):
                parse_math(invalid)

    def test_geometry_and_anchor(self):
        el = dict(id="g",type="diagram",bbox=[0,0,300,300],geometry=[
            dict(type="axes"),dict(type="ray",id="r",points=[[.25,.25],[.75,.75]]),
            dict(type="arc",center=[.25,.25],radius=.15,angles=[0,45]),
            dict(type="label",text="1",anchor="r")])
        strokes = vectorize(el)
        self.assertEqual(strokes[0]["source"],"parametric_geometry")
        self.assertEqual(strokes[-1]["semantic"],"1")
        el["geometry"].reverse()
        with self.assertRaises(VectorFallback):
            vectorize(el)

    def test_bundled_hanzi_stroke_count_and_direction(self):
        bundled = Path(__file__).resolve().parents[1]/"handwriting_board"/"hanzi_data"
        data = json.loads((bundled/"积.json").read_text())
        with patch.dict(os.environ,HANZI_DATA_DIR=str(bundled)):
            strokes = vectorize(dict(type="text",bbox=[15,40,180,205],content="积"))
        self.assertEqual(len(strokes),len(data["medians"]))
        for actual, raw in zip(strokes,data["medians"]):
            self.assertEqual(actual["animation_level"],"stroke_template")
            self.assertIn("hanzi-writer-data",actual["provenance"])
            dx,dy = raw[-1][0]-raw[0][0],raw[-1][1]-raw[0][1]
            self.assertGreaterEqual((actual["end"][0]-actual["start"][0])*dx,0)
            self.assertLessEqual((actual["end"][1]-actual["start"][1])*dy,0)

    def test_optional_hanzi_median_order(self):
        # Synthetic fixture exercises coordinate conversion; no distribution as handwriting data.
        with tempfile.TemporaryDirectory() as directory,patch.dict(os.environ,HANZI_DATA_DIR=directory):
            Path(directory,"二.json").write_text(json.dumps({"medians":[[[200,700],[750,700]],[[100,250],[850,250]]]}))
            st = vectorize(dict(type="text",bbox=[0,0,100,100],content="二"))
        self.assertEqual(len(st),2)
        self.assertIn("medians",st[0]["provenance"])
        self.assertLess(st[0]["start"][1],st[1]["start"][1])

    @unittest.skipUnless(importlib.util.find_spec("fontTools"),"fontTools required for system-font smoke test")
    def test_real_font_outline_on_median_miss(self):
        with tempfile.TemporaryDirectory() as directory,patch.dict(os.environ,HANZI_DATA_DIR=directory):
            st = vectorize(dict(type="text",bbox=[0,0,300,120],content="积分"))
        self.assertTrue(all(s["source"]=="font_outline" and s["animation_level"]=="glyph_outline" for s in st))
        self.assertGreater(len(set(s["object_id"] for s in st)),1)
