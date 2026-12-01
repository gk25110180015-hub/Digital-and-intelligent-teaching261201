import json
from pathlib import Path
import tempfile
import unittest

from handwriting_board.math_reading import read_math, ReadingReview
from handwriting_board.narration_plan import build_probe, plan, apply_reviewed_aliases, course_aliases


def words(tex):
    return read_math(tex).replace(" ","").replace("，","")


class MathReadingTests(unittest.TestCase):
    def test_functions_and_prime(self):
        self.assertEqual(read_math("f(x)"),"f x")
        self.assertEqual(read_math("f'(x)"),"f 撇 x")
        self.assertEqual(read_math("f′(x)"),"f 撇 x")
        self.assertEqual(read_math("f''(x)"),"f 两撇 x")
        self.assertEqual(words("f(x,y)"),"fxy")
        self.assertEqual(words("f(x+1)"),"f在x加一处的值")
        self.assertEqual(words("f(x)+1"),"fx加一")

    def test_fraction_power_root_and_greek(self):
        self.assertEqual(words("52/15"),"十五分之五十二")
        self.assertEqual(words(r"\frac{15}{52}"),"五十二分之十五")
        self.assertEqual(words(r"\frac{y^2}{2}"),"二分之y平方")
        self.assertEqual(words("(a+b)/(c+d)"),"a加b的和除以c加d的和")
        self.assertEqual(words("(a+b)c"),"a加b的和乘c")
        self.assertEqual(words(r"\sqrt{x+1}"),"x加一整体开平方")
        self.assertEqual(words(r"\sqrt{x}+1"),"根号x加一")
        self.assertEqual(words(r"\varphi_1(x)"),"phi一x")
        self.assertEqual(words(r"\psi_1(y)"),"psi一y")
        self.assertEqual(words(r"x_i^3"),"x下标i立方")

    def test_integral_scope_and_bounds(self):
        self.assertEqual(words(r"\iint_D f(x,y)\,\mathrm{d}\sigma"),"fxy在区域D上的二重积分")
        self.assertEqual(words(r"\int_a^b f(x)\,dx"),"从a到bf x对x的定积分".replace(" ",""))
        self.assertEqual(words(r"\int_c^d dy\int_a^b f(x,y) dx"),"从c到d从a到bfxy对x的定积分对y的定积分")
        self.assertEqual(words("[F(y)]_u^v"),"Fy取上限v、下限u作差")
        self.assertEqual(words("x=0,2"),"x等于零或二")
        self.assertEqual(words("[a,b]"),"从a到b的闭区间")
        self.assertIn("小于等于",words(r"\{(x,y)\mid0\le x\le 2\}"))
        self.assertEqual(read_math("f^{(n)}(x)","nth_derivative"), "f 在 x 处的 n 阶导数")
        self.assertIn("开区间",read_math("(a,b)","open_interval"))
        self.assertIn("坐标",read_math("(a,b)","point"))
        for ambiguous in ("(a,b)", "f^n(x)", "f^{(n)}(x)"):
            with self.assertRaises(ReadingReview):
                read_math(ambiguous)

    def test_course_aliases_only_apply_to_bound_math_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            folder=root/"narration"
            folder.mkdir()
            (folder/"pronunciation.json").write_text(json.dumps({"aliases":{"φ":"菲","ψ":"普西"}}))
            aliases=course_aliases(root,"zh-classroom-v1")
            u=dict(bindings=[{"semantic":"φ"}],source_latex=r"\varphi_1(x)",
                   spoken_text="斐一 x。",tts_text="斐一 x。",subtitle_text="斐一 x")
            apply_reviewed_aliases(u,aliases)
            self.assertEqual(u["tts_text"],"菲一 x。")
            self.assertEqual(u["source_latex"],r"\varphi_1(x)")
            u.update(bindings=[],spoken_text="斐然。")
            apply_reviewed_aliases(u,aliases)
            self.assertEqual(u["spoken_text"],"斐然。")

    def test_source_plan_and_local_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"probe"
            build_probe(root)
            base=plan(root)
            self.assertEqual(base["default_provider"],"doubao")
            prime=base["utterances"][1]
            anchors=[b for b in prime["bindings"] if b["policy"]=="word_anchor"]
            self.assertEqual([b["anchor_text"] for b in anchors],["f","撇","x"])
            self.assertEqual(len(anchors[1]["stroke_ids"]),1)
            self.assertEqual(sum(b["policy"]=="silent_attached" for b in prime["bindings"]),2)
            self.assertEqual(prime["source_latex"],"f'(x)")
            path=root/"narration"/"overrides.json"
            path.write_text(json.dumps({prime["id"]:{"spoken_text":"f 一撇 x。"}}))
            changed=plan(root)
            self.assertEqual(base["board_revision"],changed["board_revision"])
            self.assertEqual(changed["utterances"][1]["tts_text"],"f 一撇 x。")
            for first,last in zip(base["utterances"][2:],changed["utterances"][2:]):
                self.assertEqual(first,last)
