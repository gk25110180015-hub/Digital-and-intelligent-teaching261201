import os
import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from handwriting_board.ingest import adapt


class InputAdapters(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def input(self, name, content):
        path = self.root / name
        path.write_text(content, encoding="utf-8")
        return adapt(path, self.root)

    def test_transparency_and_orientation(self):
        source = self.root / "scan.png"
        image = Image.new("RGBA", (64, 40), (1, 1, 1, 0))
        ImageDraw.Draw(image).rectangle([20, 12, 45, 18], fill=(10, 20, 30, 255))
        image.save(source)
        page, = adapt(source, self.root)
        with Image.open(self.root/page["source_image"]) as derived:
            self.assertEqual(derived.getpixel((0, 0)), (255, 255, 255))
        self.assertTrue(all(e["needs_human_review"] for e in page["elements"]))
        self.assertTrue(all("source_tex" not in e for e in page["elements"]))
        flipped = self.root / "portrait.jpg"
        exif = Image.Exif()
        exif[274] = 6
        image.convert("RGB").save(flipped, exif=exif)
        rotated, = adapt(flipped, self.root)
        self.assertEqual((rotated["canvas"]["width"], rotated["canvas"]["height"]), (40, 64))

    def test_markdown_structure(self):
        pages = self.input("handout.md", "# 大纲\n\n- 本项含 $x^2$ 和 $y$.\n> 引用\n\n```tex\n$x$\n```\n\n$$\n\\frac{x}{y}\n$$\n最后一行")
        rows = [e for p in pages for e in p["elements"]]
        self.assertEqual({e["semantic_role"] for e in rows},
                         {"title", "list_item", "quote", "code", "formula", "paragraph"})
        self.assertEqual([e["source_tex"] for e in rows if e["type"] == "math"], ["x^2", "y", r"\frac{x}{y}"])
        self.assertEqual(next(e["content"] for e in rows if e["semantic_role"] == "code"), "$x$")
        self.assertEqual(rows[-1]["content"], "最后一行")

    def test_latex_environments_and_fallback(self):
        pages = self.input("handout.tex", r"""
\documentclass{article}\begin{document}
\section{积分类}
\subsection{步骤}
\begin{theorem}定理 $a=b$.\end{theorem}\begin{proof}证毕。\end{proof}
\begin{itemize}\item 第一\item 第二\end{itemize}
\begin{align*}x&=1\\ y&=2\end{align*}
\[A=\begin{pmatrix}1 & 2 \\ 3 & 4\end{pmatrix}\]
\begin{tikzpicture}\draw(0,0)--(1,1);\end{tikzpicture}
\includegraphics{missing.pdf}
\end{document}""")
        rows = [e for p in pages for e in p["elements"]]
        self.assertTrue({"theorem", "proof", "title", "subheading", "list_item", "diagram_reference"} <= {e["semantic_role"] for e in rows})
        self.assertEqual(len([e for e in rows if e["semantic_role"] == "list_item"]), 2)
        self.assertTrue(any("pmatrix" in e.get("source_tex", "") for e in rows))
        self.assertTrue(any(e["needs_human_review"] and "includegraphics" in e["content"] for e in rows))
        self.assertTrue(any(e["needs_human_review"] and "tikzpicture" in e["content"] for e in rows))

    def test_unrecognized_math_has_review_gate(self):
        page, = self.input("extended.md", "$\\newoperator{x}$")
        self.assertTrue(page["elements"][0]["needs_human_review"])
        self.assertEqual(page["elements"][0]["source_tex"], r"\newoperator{x}")

    def test_plain_review_and_source_trace(self):
        pages = self.input("lesson.txt", "先计算。x 的平方。\nx=2\n以下讨论边界。")
        rows = [e for p in pages for e in p["elements"]]
        self.assertTrue(all(e["needs_human_review"] for e in rows))
        self.assertEqual([e["source_tex"] for e in rows if e["type"] == "math"], ["x^{2}", "x=2"])
        self.assertTrue(any(e["source_text"] == "x 的平方。" for e in rows))

    def test_long_source_paginates_within_frame(self):
        pages = self.input("long.md", ("一二三四五六七八九十" * 24 + "\n\n") * 9)
        self.assertGreater(len(pages), 1)
        for page in pages:
            for el in page["elements"]:
                x, y, right, bottom = el["bbox"]
                self.assertTrue(0 <= x < right <= 1920 and 0 <= y < bottom <= 1080)

    @unittest.skipUnless(shutil.which("pdftoppm") and shutil.which("pdfinfo"), "Poppler unavailable")
    def test_pdf_page_sequence(self):
        source = self.root / "two.pdf"
        pages = [Image.new("RGB", (180, 120), color) for color in ("white", "#eeeeee")]
        for i, p in enumerate(pages):
            ImageDraw.Draw(p).text((24, 36), f"Page {i+1}", fill="black")
        pages[0].save(source, save_all=True, append_images=pages[1:])
        result = adapt(source, self.root)
        self.assertEqual([p["source_page"] for p in result], [1, 2])
        self.assertTrue(all(p["source_type"] == "pdf" and p["source_file"] == "two.pdf" for p in result))
        self.assertEqual(len({p["source_image"] for p in result}), 2)

    def test_real_examples_cover_all_ink_and_keep_math(self):
        roots = [Path(__file__).resolve().parents[2] / "生成视频的原始图片素材",
                 Path(__file__).resolve().parents[1] / "examples" / "cumulative_integrals" / "input"]
        if os.getenv("BOARD_SAMPLE_DIR"):
            roots.insert(0, Path(os.environ["BOARD_SAMPLE_DIR"]))
        sample_dir = next((r for r in roots if r.is_dir()), None)
        if sample_dir is None:
            self.skipTest("set BOARD_SAMPLE_DIR to the four original sample images")
        pages = [adapt(p, self.root)[0] for p in sample_dir.rglob("*.png")]
        pages.sort(key=lambda p: p["sample_index"])
        self.assertEqual([p["sample_index"] for p in pages], [1, 2, 3, 4])
        for page in pages:
            with Image.open(self.root/page["source_image"]) as im:
                ink = np.asarray(im.convert("RGB")).min(axis=-1) < 160
            for row in page["elements"]:
                x0, y0, x1, y1 = row["bbox"]
                ink[y0:y1, x0:x1] = False
                self.assertFalse(row["needs_human_review"])
            self.assertFalse(ink[8:-8, 10:-10].any(), page["source_file"])
        math = [e["source_tex"] for e in pages[2]["elements"] if e["type"] == "math"]
        self.assertIn(r"\frac{52}{15}", math[-1])
        self.assertTrue(any(e["content"] == "结果相同。" for e in pages[3]["elements"]))


if __name__ == "__main__":
    unittest.main()
