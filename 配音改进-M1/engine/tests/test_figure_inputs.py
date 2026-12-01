import tempfile
from pathlib import Path
import unittest

from PIL import Image

from handwriting_board.ingest_sources import source_pages
from handwriting_board.ingest_figures import dependencies, copy_figures


class FigureInputTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.src = self.root/"lecture"
        self.src.mkdir()
        (self.src/"images").mkdir()
        self.figure = self.src/"images"/"矩形.png"
        Image.new("RGB",(80,50),"red").save(self.figure)
        Image.new("RGB",(5,5),"blue").save(self.src/"unused.png")
        Image.new("RGB",(5,5),"blue").save(self.root/"outside.png")
        (self.src/"escape.png").symlink_to(self.root/"outside.png")
        self.project = self.root/"project"
        self.project.mkdir()
    def tearDown(self):
        self.tmp.cleanup()

    def parse(self,name,body):
        source=self.src/name
        source.write_text(body,encoding="utf8")
        target=self.project/name
        target.write_bytes(source.read_bytes())
        copy_figures(source,target)
        pages=source_pages(target,self.project)
        return source,[el for p in pages for el in p["elements"]]

    def test_markdown_images_and_scope(self):
        source,els=self.parse("lecture.md","标题 $a+b$ ![面积](images/矩形.png) 尾注\n\n"
                "![不存在](gone.png)\n\n![越界](escape.png)\n\n"
                "![越界](../outside.png)\n\n```md\n![示例](unused.png)\n```")
        self.assertEqual(dependencies(source),{Path("images/矩形.png")})
        figures=[e for e in els if e["type"]=="image"]
        self.assertEqual(len(figures),1)
        self.assertEqual((self.project/figures[0]["asset_path"]).read_bytes(),self.figure.read_bytes())
        self.assertEqual(figures[0]["animation_level"],"page_reveal")
        self.assertEqual([e["source_tex"] for e in els if e["type"]=="math"],["a+b"])
        self.assertTrue(all(e["needs_human_review"] for e in els if e["semantic_role"]=="unparsed_source"))
        self.assertFalse((self.project/"escape.png").exists())
        self.assertFalse((self.project/"unused.png").exists())

    def test_latex_figure_and_tikz(self):
        source,els=self.parse("lecture.tex",r"\begin{figure}[ht]\centering "
            r"\includegraphics[width=.6\linewidth]{images/矩形}\caption{面积}\end{figure}"
            r"\begin{tikzpicture}\draw(0,0)--(1,1);\end{tikzpicture}")
        self.assertEqual(dependencies(source),{Path("images/矩形.png")})
        self.assertEqual([e["type"] for e in els],["image","text","text"])
        self.assertTrue(els[-1]["needs_human_review"])
        self.assertIn("tikzpicture",els[-1]["content"])

    def test_plain_numeric_inline(self):
        _,els=self.parse("lecture.txt","计算 1+2=3。日期 2026-11-25。")
        math=[e for e in els if e["type"]=="math"]
        self.assertEqual([e["source_tex"] for e in math],["1+2=3"])
        self.assertTrue(math[0]["needs_human_review"])
        self.assertTrue(any("2026-11-25" in e["content"] for e in els))

if __name__=="__main__":
    unittest.main()
