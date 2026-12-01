import hashlib
import tempfile
import unittest
from pathlib import Path

import numpy as np
from handwriting_board.narration_audio import synthesize, write_wave, read_wave, SR
from handwriting_board.storage import read, save


class TermLibraryReleaseTests(unittest.TestCase):
    def test_synthesis_uses_the_project_release_and_rejects_changed_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            folder=p/"narration"/"term-library"
            token=folder/"terms"/"test-token"
            token.mkdir(parents=True)
            pcm=np.rint(1200*np.sin(np.arange(SR//3)*.04)).astype("<i2").tobytes()
            write_wave(token/"speech.wav",pcm)
            save(token/"source.json",dict(text="测试",voice="test-voice"))
            info=dict(voice="test-voice",source_text="测试",pcm_sha256=hashlib.sha256(pcm).hexdigest())
            spec=dict(recording="test-token",language="zh-CN",phonemes="ce4 shi4")
            index=folder/"term-audio.json"
            save(index,dict(terms={"test":spec},recordings={"test-token":info}))
            version=dict(version="fixture",registry_sha256=hashlib.sha256(index.read_bytes()).hexdigest())
            save(folder/"library.json",version)
            u=dict(id="u",spoken_text="测试。",tts_text="测试。",bindings=[],
                   pronunciation_spans=[dict(term_id="test",language="zh-CN",phonemes="ce4 shi4",
                                             start=0,end=2,text="测试",explicit_pronunciation=True)])
            save(p/"narration/plan.json",dict(board_revision="test",reading_profile="zh-classroom-v1",utterances=[u]))
            bundle=synthesize(p,provider="local-auto",voice="test-voice")
            self.assertEqual(bundle["term_library"],version)
            self.assertEqual(read_wave(p/bundle["utterances"][0]["audio_path"]),pcm)
            index.write_bytes(index.read_bytes()+b" ")
            with self.assertRaisesRegex(ValueError,"manifest"):
                synthesize(p,provider="local-auto")
