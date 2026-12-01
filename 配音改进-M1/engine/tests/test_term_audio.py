import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from handwriting_board import narration_pronunciation_audio as terms
from handwriting_board.narration_audio import SR, read_wave, write_wave, synthesize
from handwriting_board.storage import read, save


class TermAudio(unittest.TestCase):
    def test_vendor_alias_shifts_protected_term_without_changing_review(self):
        from handwriting_board.math_lexicon import apply_lexicon
        u=dict(id="review",spoken_text="求定积分。",tts_text="请计算定积分。",bindings=[])
        apply_lexicon([u])
        vendor=terms.authored_reading(u)
        self.assertEqual(u["spoken_text"],"求定积分。")
        guard=vendor["protected_terms"][0]
        self.assertEqual(vendor["spoken_text"][guard["start"]:guard["end"]],"定积分")
        self.assertEqual(guard["start"],3)
        self.assertFalse(terms.authored_reading(dict(u,tts_text="换一种说法。")).get("protected_terms"))

    def test_add_term_and_read_new_sentence_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            bank=d/"bank"
            index=d/"registry.json"
            save(index,dict(terms={},recordings={}))
            sample=d/"clip.wav"
            wave=np.rint(1500*np.sin(np.arange(SR//3)*.035)).astype("<i2")
            write_wave(sample,wave.tobytes())
            u=dict(id="new",spoken_text="新词。",tts_text="新词。",
                   pronunciation_spans=[dict(term_id="example",phonemes="xin1 ci2",language="zh-CN",
                   explicit_pronunciation=True,start=0,end=2,text="新词")])
            plan=dict(board_revision="123",reading_profile="classroom",utterances=[u])
            save(d/"narration/plan.json",plan)
            with patch.object(terms,"BANK",bank),patch.object(terms,"INDEX",index):
                n=terms.register("example",sample,"zh-CN","xin1 ci2","新词","reviewer")
                with self.assertRaisesRegex(ValueError,"requested"):
                    synthesize(d,provider="local-auto")
                b=synthesize(d,provider="local-auto",voice="reviewer")
                a=b["utterances"][0]
                self.assertEqual(read_wave(d/a["audio_path"]),wave.tobytes())
                self.assertEqual(a["events"][0]["end_s"],len(wave)/SR)
                self.assertEqual(synthesize(d,provider="local-auto",voice="reviewer")["cache_hits"],1)
                write_wave(bank/n/"speech.wav",(-wave).tobytes())
                with self.assertRaisesRegex(ValueError,"integrity"):
                    synthesize(d,provider="local-auto",voice="reviewer")
