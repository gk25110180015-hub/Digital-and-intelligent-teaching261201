import json
import unittest

from handwriting_board.greek_ipa import TABLE, iter_greek, resolve_greek


class GreekIPATests(unittest.TestCase):
    def test_exact_course_chart_readings(self):
        expected = {"α":"ˈælfə", "β":"ˈbiːtə", "γ":"ˈɡæmə", "δ":"ˈdeltə", "θ":"ˈθiːtə",
                    "λ":"ˈlæmdə", "π":"paɪ", "φ":"faɪ", "ω":"ˈəʊmɪɡə", "Σ":"ˈsɪɡmə"}
        for glyph, ipa in expected.items():
            with self.subTest(glyph=glyph):
                item = resolve_greek(glyph)
                self.assertEqual((item["glyph"], item["ipa"], item["source_id"]), (glyph, ipa, "course-chart"))
        self.assertEqual(resolve_greek("Ω")["ipa"], "ˈəʊmɪɡə")

    def test_alphabet_sizes_sources_and_forms(self):
        table = json.loads(TABLE.read_text(encoding="utf-8"))
        source = "αβγδεζηθικλμνξοπρστυφχψω"
        self.assertEqual("".join(row["glyph"] for row in table["letters"]), source)
        for glyph in source:
            record = resolve_greek(glyph)
            with self.subTest(name=record["name"]):
                for form in (glyph.upper(), record["name"].title()):
                    other = resolve_greek(form)
                    self.assertEqual((other["name"], other["ipa"]), (record["name"], record["ipa"]))
                self.assertEqual(record["source"], table["sources"][record["source_id"]])
                self.assertTrue(record["cmu"])

    def test_commands_and_variants_keep_board_glyphs(self):
        pairs = [(r"\Sigma","Σ"), (r"\phi","ϕ"), (r"\varphi","φ"), (r"\epsilon","ϵ"),
                 (r"\varepsilon","ε"), (r"\Omega","Ω"), (r"\varsigma","ς")]
        for command, glyph in pairs:
            with self.subTest(command=command):
                item = resolve_greek(command)
                self.assertEqual(item["glyph"], glyph)
                self.assertEqual(item["ipa"], resolve_greek(glyph)["ipa"])
        self.assertEqual(resolve_greek("𝛂")["canonical_glyph"], "α")

    def test_offsets_order_and_operator_identity(self):
        sentence = r"先取 (Phi 一＋Φ二)，再取 \varphi_1；Σ 表示字母，∑ 或 \sum 表示求和。"
        hits = list(iter_greek(sentence))
        self.assertEqual([hit["text"] for hit in hits], ["Phi","Φ",r"\varphi","Σ"])
        position = 0
        pieces = []
        for hit in hits:
            a,b = hit["start"],hit["end"]
            self.assertGreaterEqual(a,position)
            self.assertEqual(sentence[a:b],hit["text"])
            pieces.extend((sentence[position:a],hit["text"]))
            position = b
        self.assertEqual("".join(pieces) + sentence[position:], sentence)
        self.assertEqual(list(iter_greek(r"phishing alphabetical \alphabeta ∑ ∏ Ω µ A P")), [])


if __name__ == "__main__":
    unittest.main()
