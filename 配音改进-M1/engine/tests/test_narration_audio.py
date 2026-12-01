import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from handwriting_board.narration_audio import (
    SR, ReferenceBank, content_hash, digest, read_wave, synthesize, write_wave,
)
from handwriting_board.storage import read, save


class NarrationAudioTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name)/"project"
        self.reference = self.project.parent/"reference"
        self.reference.mkdir()
        self.phrases=[{"id":"u1","spoken_text":"f。","tts_text":"f。"},
                      {"id":"u2","spoken_text":"x。","tts_text":"x。"}]
        self.plan=dict(board_revision="ir-test",mode="read_only",reading_profile="zh-classroom-v1",utterances=self.phrases)
        self.plan_file=self.project/"narration/plan.json"
        save(self.plan_file,self.plan)
        wav=self.reference/"original.wav"
        pcm1=b"\x08\x01"*2400
        pcm2=b"\x05\x03"*4800
        write_wave(wav,pcm1+pcm2)
        segments=[]
        for u,start,raw in zip(self.phrases,[0,2400],[pcm1,pcm2]):
            events=[dict(text=u["tts_text"][0],start_s=.01,end_s=.08)]
            segments.append(dict(id=u["id"],text=u["tts_text"],sample_start=start,sample_count=len(raw)//2,
                                 track_id="demo",pcm_sha256=digest(raw),events=events,voice="zh-CN-XiaoxiaoNeural",
                                 provider="edge-tts",version="7.3.1",rate="-8%"))
        self.data=dict(audio_tracks=[dict(id="demo",filename=wav.name,sha256=digest(wav.read_bytes()))],
                       main_audio_segments=segments,stroke_probe=dict(clips=[]))
        self.index=self.reference/"数学配音样例_口语与时间轴.json"
        save(self.index,self.data)

    def test_measured_recovery_and_reference_hashes(self):
        b=synthesize(self.project)
        self.assertEqual(b["cache_hits"],0)
        self.assertEqual([2400,4800],[u["sample_count"] for u in b["utterances"]])
        self.assertEqual(b["utterances"][1]["duration_s"],.2)
        wav=self.project/b["utterances"][0]["audio_path"]
        self.assertEqual(digest(read_wave(wav)),self.data["main_audio_segments"][0]["pcm_sha256"])
        wav.write_bytes(b"truncated")
        self.assertEqual(synthesize(self.project)["cache_hits"],1)
        self.plan["utterances"][0]["subtitle_text"]="subtitle only"
        save(self.plan_file,self.plan)
        self.assertEqual(synthesize(self.project)["cache_hits"],2)
        self.data["main_audio_segments"][1]["sample_start"]-=1
        save(self.index,self.data)
        with self.assertRaisesRegex(ValueError,"checksum"):
            ReferenceBank(self.reference)

    def test_new_and_receipt_backed_plans_select_doubao_without_a_cli_flag(self):
        from handwriting_board import __main__ as cli
        from handwriting_board.native_sentence import doubao
        for marker in ({"default_provider":"doubao"}, {"reused_native_receipts_sha256":"a"*64}):
            with self.subTest(marker=marker):
                save(self.plan_file,dict(self.plan,**marker))
                with patch.object(cli,"validate_project"), \
                     patch.object(doubao,"synthesize",return_value=(b"\x04\x01"*2400,[])):
                    self.assertEqual(cli.main(["narrate","synthesize","--project",str(self.project)]),0)
                bundle=read(self.plan_file.parent/"audio_bundle.json")
                self.assertEqual(bundle["provider_mode"],"doubao")
                self.assertTrue(all(u["voice"]==doubao.VOICE for u in bundle["utterances"]))

    def test_explicit_reference_materials_and_provider_override_new_default(self):
        save(self.plan_file,dict(self.plan,default_provider="doubao"))
        for kwargs in ({"reference":self.reference},{"provider":"reference"}):
            with self.subTest(options=kwargs):
                self.assertEqual(synthesize(self.project,**kwargs)["provider_mode"],"reference")
        # An old caller can pass a library without specifying a provider.
        with patch("handwriting_board.narration_pronunciation_audio.load_term_library",return_value=None) as load:
            self.assertEqual(synthesize(self.project,term_library=self.project/"test-library")["provider_mode"],"reference")
            load.assert_called_once_with(self.project/"test-library")
        with patch("handwriting_board.native_sentence.doubao.synthesize",return_value=(b"\x04\x01"*2400,[])):
            self.assertEqual(synthesize(self.project,provider="doubao",reference=self.reference)["provider_mode"],"doubao")

    def test_interrupted_project_resume_and_review_guard(self):
        self.phrases[1]["tts_text"]="不同。"
        save(self.plan_file,self.plan)
        with self.assertRaisesRegex(ValueError,"no matching"):
            synthesize(self.project)
        self.assertFalse((self.plan_file.parent/"audio_bundle.json").exists())
        self.assertEqual(len(list((self.plan_file.parent/"audio-cache").glob("*.wav"))),1)
        self.phrases[1]["tts_text"]="x。"
        save(self.plan_file,self.plan)
        self.assertEqual(synthesize(self.project)["cache_hits"],1)
        self.phrases[0]["needs_reading_review"]="ambiguous"
        save(self.plan_file,self.plan)
        with self.assertRaisesRegex(ValueError,"Review"):
            synthesize(self.project)

    def test_failed_provider_does_not_publish_partial_audio(self):
        def failing(folder,*_):
            (folder/"speech.wav").write_bytes(b"partial")
            raise RuntimeError("test failure")
        with patch("handwriting_board.narration_audio.online",side_effect=failing):
            with self.assertRaisesRegex(RuntimeError,"test failure"):
                synthesize(self.project,"edge-preview")
        cache=self.plan_file.parent/"audio-cache"
        self.assertEqual(list(cache.iterdir()),[])
