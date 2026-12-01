import json
from pathlib import Path
import unittest
from handwriting_board.math_lexicon import annotate,DICTIONARY,lexical_synthesis_units
from handwriting_board.math_reading import read_math, LETTERS


class MathLexiconTests(unittest.TestCase):
    lex=json.loads(DICTIONARY.read_text(encoding='utf8'))

    def annotated(self,text,glyphs=()):
        row=dict(spoken_text=text,tts_text=text,bindings=[dict(semantic=g) for g in glyphs])
        annotate(row,self.lex)
        for item in row.get("pronunciation_spans",[]):
            self.assertEqual(text[item["start"]:item["end"]],item["text"])
        return row

    def test_prioritized_term_boundary_and_tone(self):
        row=self.annotated("把二重积分化成两个定积分。")
        self.assertEqual(row["tts_text"],"把二重积分，化成两个定积分。")
        self.assertEqual([t["text"] for t in row["protected_terms"]],["二重积分","定积分"])
        self.assertEqual(row["phrase_breaks"][0]["after"],5)
        self.assertEqual(row["pronunciation_spans"][0]["phonemes"],"er4 chong2 ji1 fen1")

    def test_iterated_integral_requires_native_pinyin_in_every_occurrence(self):
        row=self.annotated("累次积分中要做两次定积分，这就是累次积分。")
        readings=row["pronunciation_spans"]
        self.assertEqual(len(readings),2)
        self.assertTrue(all(s["text"]=="累次积分" and s["phonemes"]=="lei3 ci4 ji1 fen1"
                            and s["native_required"] and not s["explicit_pronunciation"] for s in readings))

    def test_script_labels_require_two_indices_and_preserve_operators(self):
        self.assertEqual(read_math("x_n"), "x n")
        self.assertEqual(read_math("x_{n+1}"), "编号为 n 加一 的 x")
        self.assertEqual(read_math("x_n+1"), "x n，加一")
        self.assertEqual(read_math("a_i^j"), "a 下标 i，上标 j")
        self.assertEqual(read_math("a_i^2", "paired_indices"), "a 下标 i，上标 二")
        self.assertEqual(read_math("a_i^j", "indexed_power"), "a 下标 i 的 j 次方")
        self.assertEqual(read_math("a_i^2"), "a 下标 i 平方")
        self.assertEqual(read_math("x^3"), "x 立方")
        self.assertEqual(read_math(r"\sum_{k=1}^{n} k^2"), "对 k 从 一 到 n 求和，每项是 k 平方")
        self.assertEqual(read_math("f^{(n)}(x)", "nth_derivative"), "f 在 x 处的 n 阶导数")

    def test_context_and_repeated_objects(self):
        row=self.annotated("曲线和曲线作差。")
        self.assertEqual([t["phonemes"] for t in row["pronunciation_spans"]],["qu3 xian4","qu3 xian4","zuo4 cha1"])
        no=self.annotated("一撇，phishing。")
        self.assertFalse(no.get("pronunciation_spans"))
        row=self.annotated("f 撇 x 和 phi 与 psi",("'", "ϕ","ψ"))
        self.assertEqual([t["phonemes"] for t in row["pronunciation_spans"]],["pie3","faɪ","saɪ"])

    def test_compound_prosody_with_inner_pronunciation(self):
        row=self.annotated("计算曲线积分然后作差。")
        units=lexical_synthesis_units(row)
        self.assertEqual("".join(x["text"] for x in units),row["spoken_text"])
        self.assertEqual([x["text"] for x in units if x["protected"]],["曲线积分","作差"])
        compound=next(x for x in units if x["text"]=="曲线积分")
        self.assertEqual(compound["pause_after_ms"],200)
        self.assertEqual([s["text"] for s in compound["spans"]],["曲线"])
        row["phrase_breaks"]=[dict(after=3,kind="short")]
        with self.assertRaises(ValueError):
            lexical_synthesis_units(row)

    def test_ordinary_term_break_is_sent_to_tts(self):
        row=self.annotated("化成两个定积分然后求解。")
        self.assertFalse(row.get("pronunciation_spans"))
        self.assertEqual(row["tts_text"],"化成两个定积分，然后求解。")
        units=lexical_synthesis_units(row)
        self.assertEqual([(x["text"],x["pause_after_ms"]) for x in units],
                         [("化成两个",0),("定积分",200),("然后求解。",0)])

    def test_symbol_recognition(self):
        self.assertEqual([LETTERS[c] for c in "φϕΦψΨ"],["phi"]*3+["psi"]*2)
        self.assertEqual(read_math(r"\varphi_1(x)").replace(" ",""),"phi一x")
        self.assertEqual(read_math(r"\psi_2(y)").replace(" ",""),"psi二y")
        self.assertEqual(read_math(r"\alpha"),"alpha")
        self.assertEqual(read_math("Ω"),"omega")
