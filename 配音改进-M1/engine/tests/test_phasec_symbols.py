"""Verify authorship coverage and the pen geometry used by the integral lesson."""
import json
import math
from pathlib import Path
import unittest

from handwriting_board.phasec_symbols import PENS, symbol_template, template_metadata
from handwriting_board.vector_parser import parse_math, VectorFallback


def leaf_symbols(node):
    if node.kind in {"glyph","delimited","literal","operator"}:
        yield from node.value
    for child in node.children:
        yield from leaf_symbols(child)


class PhaseCSymbols(unittest.TestCase):
    def test_all_original_slide_tokens_have_centerlines(self):
        catalog = Path(__file__).resolve().parents[1]/"handwriting_board/sample_integrals.json"
        chars = set()
        for page in json.loads(catalog.read_text()).values():
            for element in page["blocks"]:
                text = element["content"]
                chars.update(leaf_symbols(parse_math(text)) if element["role"] in
                             {"formula","derivation"} else text)
        chars = {c for c in chars if not c.isspace() and not "\u3400"<=c<="\u9fff"}
        self.assertTrue(set("∫∬≤φψσ")<=chars)
        for char in chars|set(PENS)|set("∈≥√"):
            with self.subTest(char=char):
                width, paths = symbol_template(char)
                self.assertGreater(width,0)
                self.assertTrue(paths)
                for path in paths:
                    self.assertGreaterEqual(len(path),2)
                    self.assertTrue(all(math.isfinite(x) and math.isfinite(y) for x,y in path))
                    self.assertGreater(sum(math.dist(a,b) for a,b in zip(path,path[1:])),0)
                meta = template_metadata(char)
                self.assertEqual(meta["stroke_count"],len(paths))
                self.assertIn("U+",meta["provenance"])
                self.assertEqual(meta["source"],"designed_symbol_template")

    def test_smooth_integrals_and_both_directions(self):
        single = symbol_template("∫")[1][0]
        self.assertGreater(len(single),45)
        self.assertLess(max(math.dist(a,b) for a,b in zip(single,single[1:])),.05)
        self.assertLess(single[0][1],single[-1][1])
        double = symbol_template("∬")[1]
        self.assertEqual(len(double),2)
        self.assertEqual(double[0],single)
        self.assertTrue(all(abs(x2-x1-.43)<1e-12 and y1==y2
                            for (x1,y1),(x2,y2) in zip(*double)))
        up = symbol_template("∬","bottom_up_integrals")[1]
        self.assertEqual(up,[list(reversed(p)) for p in double])

    def test_inequality_and_greek_are_distinct(self):
        angle,bar = symbol_template("≤")[1]
        self.assertLess(angle[1][0],angle[0][0])
        self.assertLess(angle[1][0],angle[-1][0])
        self.assertGreater(bar[0][1],max(y for x,y in angle))
        self.assertLess(bar[0][0],bar[-1][0])
        curly = symbol_template("φ")[1]
        straight = symbol_template("ϕ")[1]
        psi = symbol_template("ψ")[1]
        self.assertEqual(len(curly),1)
        self.assertEqual(len(straight),2)
        self.assertNotEqual(curly,straight)
        self.assertGreater(curly[0][-1][1],0)
        self.assertGreater(psi[1][-1][1],max(y for _,y in psi[0]))
        self.assertNotEqual(symbol_template("Φ"),symbol_template("Ψ"))

    def test_teaching_integral_hooks_and_translation(self):
        regular_width, (old,) = symbol_template("∫")
        teaching_width, (new,) = symbol_template("∫","teaching")
        self.assertEqual(regular_width,teaching_width)
        def hook_depths(points):
            heights = [y for _,y in points]
            return heights[0]-min(heights), max(heights)-heights[-1]
        old_top,old_bottom = hook_depths(old)
        new_top,new_bottom = hook_depths(new)
        self.assertGreater(new_top,2*old_top)
        self.assertGreater(new_bottom,2*old_bottom)
        self.assertGreater(new[0][1],new[1][1])   # top hook initially climbs
        self.assertLess(new[-1][1],new[-2][1])    # bottom hook finishes upwards
        first,second = symbol_template("∬","teaching")[1]
        self.assertEqual(first,new)
        self.assertEqual(second,[(x+.43,y) for x,y in first])
        for ch in (set(PENS)|set("∭≥"))-{"∫","∬"}:
            self.assertEqual(symbol_template(ch,"teaching"),symbol_template(ch),ch)

    def test_teaching_tex_integrals_follow_style(self):
        from handwriting_board.vector import vectorize
        for tex,glyph,count in ((r"\int_0^2","∫",1),(r"\iint_D","∬",2)):
            element = dict(type="math",source_tex=tex,bbox=[0,0,400,400],id="probe")
            def integrals(style):
                e=dict(element,style={"writing_mode":"phase_c","symbol_style":style})
                return [s for s in vectorize(e) if s["semantic"]==glyph]
            old,new = integrals("standard"),integrals("teaching")
            self.assertEqual(len(old),count)
            self.assertEqual(len(new),count)
            for a,b in zip(old,new):
                self.assertNotEqual(a["points"],b["points"])
                self.assertIn("/teaching/",b["provenance"])

    def test_unknown_symbols_and_styles_are_explicit(self):
        self.assertIsNone(symbol_template("♞"))
        with self.assertRaises(VectorFallback):
            template_metadata("♞")
        with self.assertRaises(VectorFallback):
            symbol_template("∫","unspecified")


if __name__=="__main__":
    unittest.main()
