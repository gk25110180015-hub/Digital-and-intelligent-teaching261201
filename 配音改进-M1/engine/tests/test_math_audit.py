import os
import json
from pathlib import Path
import tempfile
import unittest

from handwriting_board.math_audit import CATALOG, compiler_command, compile_formula, formula_artifact, inline_formulae, reference_check


class MathAuditTests(unittest.TestCase):
    def test_source_formula_and_prose_changes(self):
        page = next(iter(json.loads(CATALOG.read_text()).values()))
        rows = []
        for index,b in enumerate(page["blocks"],1):
            math = b["role"] in ("formula","derivation")
            row = dict(content=b["content"],source_text=b["content"],bbox=b["bbox"],source_region=b["bbox"],
                       semantic_role=b["role"],type="math" if math else "text",reading_order=index)
            if math:
                row["source_tex"] = b["content"]
            rows.append(row)
        ir = {"sample_index":page["sample_index"],"canvas":{"width":page["width"],"height":page["height"]},"elements":rows}
        self.assertEqual(reference_check(ir,page)[1],[])
        rows[0]["source_text"] += "！"
        next(e for e in rows if e["type"]=="math")["source_tex"] = "0"
        _, errors = reference_check(ir,page)
        self.assertEqual(len(errors),2)
        self.assertTrue(any("source_tex" in e for e in errors))

    def test_svg_compiler_availability_and_object_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = formula_artifact(r"\int_0^2\frac{52}{15}+\sqrt{x^2}",Path(tmp),"audit",None)
            self.assertEqual(f["compiler"]["status"],"unavailable")
            self.assertEqual(f["required_objects"]["fraction_bar"],1)
            self.assertIn("radical",Path(tmp,"audit.svg").read_text())
            self.assertGreater(f["strokes"],10)

    def test_inline_matches_source_order_without_duplicate_intervals(self):
        text = "在矩形区域 D = [a,b] × [c,d] 上"
        self.assertEqual(inline_formulae(text),[r"D=[a,b]\times[c,d]"])
        self.assertEqual(inline_formulae("x² = 2x，所以 x = 0, 2。"),["x^2=2x","x=0,2"])

    @unittest.skipUnless(compiler_command(),"离线 Tectonic 未安装")
    def test_actual_tex_compiles_and_invalid_tex_fails(self):
        tool = compiler_command()
        roots = [Path(tool).parents[1]/"cache"/"tectonic",Path.home()/".cache"/"tectonic",
                 Path.home()/"Library/Caches/TectonicProject.Tectonic"]
        if not (any((r/"formats").is_dir() for r in roots) or os.environ.get("BOARD_TEX_BUNDLE")
                or os.environ.get("TECTONIC_CACHE_DIR")):
            self.skipTest("本机未安装离线 TeX 资源，在部署主机执行编译测试")
        result = compile_formula(r"\iint_D \frac{x}2",tool)
        self.assertEqual(result["status"],"compiled",result)
        self.assertEqual(compile_formula(r"\invalidAuditMacro",tool)["status"],"failed")
