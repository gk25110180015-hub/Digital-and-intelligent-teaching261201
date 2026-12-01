import json
from pathlib import Path
import tempfile
import unittest

from handwriting_board.math_lexicon import apply_lexicon, DICTIONARY
from handwriting_board.math_reading import GREEK_TABLE, read_math
from handwriting_board.narration_plan import plan
from handwriting_board.pipeline import create_project


class GreekVoiceLibraryTests(unittest.TestCase):
    def test_letter_names_and_explicit_math_context(self):
        table=json.loads(GREEK_TABLE.read_text())
        self.assertEqual(len(table["letters"]),24)
        for letter in table["letters"]:
            name=letter["name"]
            forms=[letter["lower"],letter["upper"],*letter["variants"],*letter["tex_commands"]]
            with self.subTest(name=name):
                self.assertTrue(all(read_math(form)==name for form in forms))
                u=dict(spoken_text=name,tts_text=name,bindings=[],source_latex=letter["lower"])
                apply_lexicon([u])
                span,=u["pronunciation_spans"]
                self.assertEqual((span["term_id"],span["phonemes"]),(name,letter["pronunciation"]["phonemes"]))
        plain=dict(spoken_text="alpha",tts_text="alpha",bindings=[],source_text="alpha")
        apply_lexicon([plain])
        self.assertNotIn("pronunciation_spans",plain)
        inline=dict(spoken_text="读作alpha",tts_text="读作alpha",bindings=[],source_text=r"读作 \(\alpha\)")
        apply_lexicon([inline])
        self.assertEqual(inline["pronunciation_spans"][0]["term_id"],"alpha")

    def test_project_snapshot_controls_both_reading_and_term_identification(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            source=base/"lesson.md"
            source.write_text("$$\n\\alpha\n$$\n")
            root=create_project([source],base/"lesson",settings={"mode":"auto"}).parent
            baseline=plan(root)["utterances"][0]
            self.assertEqual(baseline["spoken_text"],"alpha。")
            snapshot=base/"bank"
            snapshot.mkdir()
            (root/"narration"/"term-library").symlink_to(snapshot,target_is_directory=True)
            table=json.loads(GREEK_TABLE.read_text())
            row=next(row for row in table["letters"] if row["name"]=="alpha")
            row["name"]="testalpha"
            row["pronunciation"]["phonemes"]="TEST"
            (snapshot/GREEK_TABLE.name).write_text(json.dumps(table))
            lex=json.loads(DICTIONARY.read_text())
            lex["version"]="fixture"
            (snapshot/DICTIONARY.name).write_text(json.dumps(lex))
            updated=plan(root)
            self.assertEqual(updated["pronunciation_lexicon_version"],"fixture")
            utterance,=updated["utterances"]
            self.assertEqual(utterance["spoken_text"],"testalpha。")
            self.assertEqual(utterance["pronunciation_spans"][0]["phonemes"],"TEST")
            (snapshot/GREEK_TABLE.name).unlink()
            with self.assertRaises(FileNotFoundError):
                plan(root)
