import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from handwriting_board import native_sentence
from handwriting_board.narration_audio import content_hash, synthesize
from handwriting_board.storage import read, save


class NativeSentenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.plan_file = self.root / "narration" / "plan.json"
        self.bundle_file = self.root / "narration" / "audio_bundle.json"
        self.units = [
            {"id": "u1", "spoken_text": "先求二重积分。", "tts_text": "先求二重积分。",
             "protected_terms": [{"start": 2, "end": 6, "text": "二重积分"}],
             "native_controls": [dict(start=3, end=4, text="重", kind="pinyin", value="chong2")]},
            {"id": "u2", "spoken_text": "然后核对积分限。", "tts_text": "然后核对积分限。"},
        ]
        self.save_plan()

    def save_plan(self):
        save(self.plan_file, dict(board_revision="test", reading_profile="classroom",
                                  utterances=self.units))

    @staticmethod
    def fake_audio(request):
        # Different complete requests have independently identifiable PCM.
        value = bytes.fromhex(content_hash(request)[:4])
        return value * 2400, []

    def test_native_sends_whole_sentences_and_context_retry_reuses_neighbor(self):
        with patch.object(native_sentence.doubao, "synthesize", side_effect=self.fake_audio) as service, \
             patch("handwriting_board.narration_audio.cached_utterance",
                   side_effect=AssertionError("legacy splice path called")):
            before = synthesize(self.root, provider="doubao")
            texts = [call.args[0]["body"]["text"] for call in service.call_args_list]
            self.assertEqual(texts, [u["spoken_text"] for u in self.units])
            self.units[0].update(pronunciation_strategy="contextual_sentence_retry",
                                 retry_context="请顺着前一句“先确定区域”继续。")
            self.save_plan()
            after = synthesize(self.root, provider="doubao")
            self.assertEqual(service.call_count, 3)
            body = service.call_args.args[0]["body"]
            self.assertIn(self.units[0]["retry_context"], " ".join(body["voice_settings"]["instructions"]))
            self.assertEqual(body["text"], self.units[0]["spoken_text"])
            self.assertEqual(after["cache_hits"], 1)
            first, second = after["utterances"]
            self.assertNotEqual(before["utterances"][0]["pcm_sha256"], first["pcm_sha256"])
            for field in ("request_hash", "raw_sha256", "pcm_sha256", "audio_path", "raw_audio_path"):
                self.assertEqual(before["utterances"][1][field], second[field])
            self.units[0]["retry_context"] += " 此处强调积分次序。"
            self.save_plan()
            revised = synthesize(self.root, provider="doubao")
            self.assertNotEqual(first["request_hash"], revised["utterances"][0]["request_hash"])
            self.assertEqual(revised["cache_hits"], 1)

    def test_old_reference_route_does_not_call_native(self):
        with patch.object(native_sentence, "cached_sentence", side_effect=AssertionError("native path called")), \
             patch("handwriting_board.narration_audio.ReferenceBank") as bank:
            bank.return_value.match.return_value = None
            with self.assertRaisesRegex(ValueError, "no matching"):
                synthesize(self.root)  # Existing caller relies on reference-only.

    def test_unmapped_provider_words_are_flagged_and_removed_from_anchors(self):
        words = [dict(text="无关文本", start_ms=0, end_ms=20)]
        with patch.object(native_sentence.doubao, "synthesize", return_value=(b"\x10\x01"*2400, words)):
            entry = synthesize(self.root, provider="doubao")["utterances"][0]
        self.assertEqual(entry["provider_text_check"], {"status": "needs_review", "text": "无关文本"})
        self.assertEqual(entry["alignment_status"], "unmapped_provider_events")
        self.assertEqual(entry["events"], [])

    def test_failed_retry_keeps_published_bundle_and_audio(self):
        with patch.object(native_sentence.doubao, "synthesize", side_effect=self.fake_audio):
            previous = synthesize(self.root, provider="doubao")
        published = self.bundle_file.read_bytes()
        self.units[1]["spoken_text"] = self.units[1]["tts_text"] = "重新核对积分限。"
        self.save_plan()
        with patch.object(native_sentence.doubao, "synthesize", side_effect=RuntimeError("service failed")):
            with self.assertRaisesRegex(RuntimeError, "service failed"):
                synthesize(self.root, provider="doubao")
        self.assertEqual(self.bundle_file.read_bytes(), published)
        for unit in previous["utterances"]:
            self.assertTrue((self.root / unit["audio_path"]).is_file())

    def test_unsupported_control_fails_before_provider_call(self):
        self.units[0]["native_controls"][0]["kind"] = "unsupported-alphabet"
        self.save_plan()
        for name in ("doubao", "qwen"):
            with self.subTest(name=name), patch.object(native_sentence.PROVIDERS[name], "synthesize") as service:
                with self.assertRaisesRegex(ValueError, "support"):
                    synthesize(self.root, provider=name)
                service.assert_not_called()
        self.assertFalse(self.bundle_file.exists())

    def test_provider_normalization_accepts_mapped_alias_and_reports_missing_text(self):
        rules = [dict(start=0, end=1, text="φ", kind="alias", value="fie")]
        for returned, status in [("fie 一", "matched"), ("φ 一", "matched"),
                                 ("fie 二", "needs_review"), (None, "not_returned")]:
            with self.subTest(returned=returned):
                review = native_sentence.provider_text_check("φ 一。", rules, {"provider_normalized_text": returned})
                self.assertEqual(review["status"], status)

    def test_classroom_lexicon_controls_reach_both_native_models(self):
        from handwriting_board.math_lexicon import apply_lexicon
        text = "用累次积分解释 phi 一。"
        unit = dict(spoken_text=text, tts_text=text, bindings=[dict(semantic="φ")])
        apply_lexicon([unit])
        doubao, _, _ = native_sentence.compile_request(unit, "doubao", None, "-8%")
        body = doubao["body"]
        self.assertEqual(body["pronunciation_dictionary"]["tone"],
                         ["累次积分/(lei3)(ci4)(ji1)(fen1)", "phi/fye"])
        self.assertEqual(body["voice_settings"]["instructions"], [native_sentence.STYLE, native_sentence.PHI_GUIDE])
        self.assertEqual(body["voice_settings"]["speed"], 0.92)
        qwen, _, _ = native_sentence.compile_request(unit, "qwen", None, "-8%")
        self.assertIn('ph="lei3 ci4 ji1 fen1"', qwen["body"]["input"]["text"])
        self.assertIn('ph="F AY1"', qwen["body"]["input"]["text"])

    def test_old_cached_split_alias_gains_real_word_anchor_without_synthesis(self):
        text = "取，phi 一。"
        rule = dict(start=2, end=5, text="phi", kind="alias", value="fie")
        self.units = [dict(id="g", spoken_text=text, tts_text=text, native_controls=[rule])]
        self.save_plan()
        words = [dict(text=t, start_ms=a, end_ms=b) for t, a, b in
                 [("取", 0, 10), ("，", 10, 10), ("F", 20, 30), ("IE", 32, 50), ("一。", 58, 75)]]
        with patch.object(native_sentence.doubao, "synthesize", return_value=(b"\x10\x01"*2400, words)):
            old = synthesize(self.root, provider="doubao")["utterances"][0]
        meta = self.plan_file.parent / "audio-cache" / "native" / (old["cache_key"] + ".json")
        rec = read(meta)
        rec.update(events=[], events_sha256=content_hash([]), alignment_status="unmapped_provider_events")
        save(meta, rec)
        with patch.object(native_sentence.doubao, "synthesize", side_effect=AssertionError("cache missed")):
            new = synthesize(self.root, provider="doubao")["utterances"][0]
        self.assertTrue(new["cache_hit"])
        self.assertEqual(new["raw_sha256"], old["raw_sha256"])
        self.assertEqual(new["audio_sha256"], old["audio_sha256"])
        self.assertEqual(new["alignment_status"], "provider_events")
        self.assertEqual([e["text"] for e in new["events"]], ["取", "phi", "一"])
        alias = new["events"][1]
        self.assertEqual((alias["start_s"], alias["end_s"]), (.020, .050))
        self.assertEqual(alias["provider_event_span"], [2, 4])
        self.assertEqual(alias["spoken_span"], [2, 5])
        self.assertEqual(new["pronunciation_mappings"][0]["returned_normalized_span"], [1, 4])
        self.assertEqual(read(meta)["events"], new["events"])

    def test_alias_part_of_one_provider_event_has_no_independent_anchor(self):
        text = "取φ下限"
        rules = [dict(start=1, end=2, text="φ", kind="alias", value="fie")]
        words = [dict(text=t, start_ms=a, end_ms=b) for t, a, b in
                 [("取f", 0, 10), ("ie下", 12, 35), ("限", 38, 50)]]
        events, status = native_sentence.mapped_events(text, rules, {"alignment_events": words}, .1)
        self.assertEqual(status, "provider_events")
        self.assertEqual([e["text"] for e in events], ["取φ下", "限"])
        self.assertEqual((events[0]["start_s"], events[0]["end_s"]), (0, .035))

    def test_ssml_markup_ranges_and_mixed_echoed_aliases(self):
        text = "φ 和 ψ"
        rules = [dict(start=0, end=1, text="φ", kind="alias", value="fie"),
                 dict(start=4, end=5, text="ψ", kind="alias", value="sigh")]
        body = native_sentence.qwen.build_request(text, rules)
        positions = native_sentence.rule_positions(text, rules, body, "fie，和 ψ")
        for row, rule, normalized_span in zip(positions, rules, [[0, 3], [4, 5]]):
            lo, hi = row["request_span"]
            self.assertEqual(body["input"]["text"][lo:hi],
                             '<sub alias="{}">{}</sub>'.format(rule["value"], rule["text"]))
            self.assertEqual(row["returned_normalized_span"], normalized_span)
