"""Trace the chosen classroom reading from knowledge records to a real request body."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil
import unittest
from unittest.mock import patch

from handwriting_board import native_sentence
from handwriting_board.narration_audio import content_hash, digest, measure, write_wave
from handwriting_board.reading_retrieval import CORPUS, DEFAULT_PROFILE, GreekReadingIndex


def row(text, **extras):
    return dict(id="g", spoken_text=text, tts_text=text, reading_rag=dict(DEFAULT_PROFILE), **extras)


class RetrievedReadings(unittest.TestCase):
    def test_24_entries_with_variants_and_exact_aliases(self):
        index = GreekReadingIndex()
        letters = json.loads((CORPUS/"greek-letters.json").read_text(encoding="utf-8"))["letters"]
        self.assertEqual(len(letters), 24)
        for letter in letters:
            for form in [letter["name"], letter["lower"], letter["upper"], *letter["variants"], *letter["tex_commands"]]:
                records = index.search(form)
                self.assertEqual({r["letter"] for r in records}, {letter["name"]})
                self.assertTrue(all(r["sources"] for r in records))
                self.assertTrue(any("url" in s for r in records for s in r["sources"]))
        forms = index.search(r"\varphi")
        self.assertEqual({(h["language"], h["phonemes"]) for h in forms},
                         {("en", "faɪ"), ("en", "fiː"), ("el", "fi")})
        self.assertEqual(index.search("phishing"), [])
        xi, = index.search("xi")
        self.assertEqual(xi["phonemes"], "Z IY1")
        self.assertFalse(xi["classroom_evidence"]["compatible_feature"])
        self.assertNotIn(xi["classroom_evidence"]["summary"], xi["guide"])

    def test_pinned_same_voice_audio_replays_or_fails_without_provider(self):
        u = row("看 phi 一。")
        req, voice, _ = native_sentence.compile_request(u, "doubao", None, "-8%")
        evidence = req["reading_evidence"]
        pcm = b"\x23\x01" * 4800
        with TemporaryDirectory() as tmp, patch.object(native_sentence.doubao,"synthesize") as service:
            root = Path(tmp)
            clip = root/"selected.wav"
            write_wave(clip, pcm)
            record = root/"entry.json"
            metrics = measure(clip, [], u["spoken_text"])
            entry = dict(**metrics, provider="doubao", model=native_sentence.doubao.MODEL, voice=voice, rate="-8%",
                         utterance_id=u["id"], spoken_text=u["spoken_text"], tts_text=u["tts_text"],
                         reading_hash=native_sentence.reading_hash(u,"doubao",evidence), reading_evidence=evidence,
                         events=[], events_sha256=content_hash([]), audio_path=clip.name,
                         repair_provenance=dict(target_ipa="faɪ", donor_voice=voice, donor_pcm_sha256=digest(pcm)))
            record.write_text(json.dumps(entry,ensure_ascii=False), encoding="utf-8")
            u["selected_same_voice_repair"] = dict(record_path=record.name, record_sha256=digest(record.read_bytes()))
            replay = native_sentence.cached_sentence(root,root/"unused",u,"doubao",None,"-8%","course")
            self.assertEqual(replay["pcm_sha256"], digest(pcm))
            self.assertTrue(replay["cache_hit"])
            native_sentence.check_published_reading(u,replay,"doubao")
            with self.assertRaisesRegex(ValueError,"selected repair"):
                native_sentence.check_published_reading(u,entry,"doubao")
            other_selection = dict(u, selected_same_voice_repair=dict(record_path=record.name,record_sha256="7"*64))
            with self.assertRaisesRegex(ValueError,"selected repair"):
                native_sentence.check_published_reading(other_selection,replay,"doubao")
            no_selection = u.copy()
            no_selection.pop("selected_same_voice_repair")
            with self.assertRaisesRegex(ValueError,"selected repair"):
                native_sentence.check_published_reading(no_selection,replay,"doubao")
            with self.assertRaisesRegex(ValueError,"rate"):
                native_sentence.cached_sentence(root,root/"unused",u,"doubao",None,"+0%","course")
            write_wave(clip,pcm[::-1])
            with self.assertRaisesRegex(ValueError,"hash"):
                native_sentence.cached_sentence(root,root/"unused",u,"doubao",None,"-8%","course")
            u["selected_same_voice_repair"]["record_path"] = "../out.json"
            with self.assertRaisesRegex(ValueError,"outside"):
                native_sentence.cached_sentence(root,root/"unused",u,"doubao",None,"-8%","course")
            service.assert_not_called()

    def test_doubao_grounding_survives_repeated_mentions_and_old_aliases(self):
        text = "phi 一与 phi 二。"
        u = row(text, native_controls=[dict(start=i, end=i+3, text="phi", kind="alias", value="fye") for i in [0,7]])
        request, _, rules = native_sentence.compile_request(u, "doubao", None, "-8%")
        evidence = request["reading_evidence"]
        self.assertEqual([(m["start"],m["end"]) for m in evidence["query_spans"]], [(0,3),(7,10)])
        selected = evidence["decisions"][0]
        self.assertEqual((selected["variant"],selected["phonemes"],selected["alias"]), ("en-fai","faɪ",None))
        self.assertIn("fly", selected["guide"])
        self.assertIn(selected["guide"], request["body"]["voice_settings"]["instructions"])
        self.assertNotIn("pronunciation_dictionary", request["body"])
        self.assertNotIn("reading_evidence", request["body"])
        self.assertEqual(rules, [])
        self.assertEqual({s["id"] for hit in evidence["hits"] if hit["id"] == selected["record_id"]
                          for s in hit["sources"]}, set(selected["source_ids"]))
        alternate = dict(u, reading_rag=dict(DEFAULT_PROFILE,phi_variant="en-fii"))
        different = native_sentence.compile_request(alternate,"doubao",None,"-8%")[0]
        self.assertEqual(different["body"]["pronunciation_dictionary"]["tone"], ["phi/fee"])
        self.assertNotEqual(content_hash(request), content_hash(different))
        self.assertNotEqual(native_sentence.reading_hash(u,"doubao"), native_sentence.reading_hash(alternate,"doubao"))
        self.assertEqual(native_sentence.reading_hash(u,"qwen"), native_sentence.reading_hash(alternate,"qwen"))

    def test_course_program_and_unrelated_cues_keep_existing_request(self):
        lexical = row("比较 phi、psi 和 α。")
        req, _, _ = native_sentence.compile_request(lexical,"doubao",None,"-8%")
        self.assertEqual({d["letter"] for d in req["reading_evidence"]["decisions"]}, {"alpha","psi","phi"})
        self.assertIn("α/alpha",req["body"]["pronunciation_dictionary"]["tone"])
        ordinary = row("这里没有字母名称，phishing 也是普通词。")
        legacy = dict(ordinary)
        legacy.pop("reading_rag")
        for name in ("qwen","doubao"):
            self.assertEqual(native_sentence.compile_request(ordinary,name,None,"-8%"),
                             native_sentence.compile_request(legacy,name,None,"-8%"))
        self.assertEqual(native_sentence.reading_hash(ordinary,"doubao"), native_sentence.reading_hash(legacy))
        _, _, trace = GreekReadingIndex().augment(row("Σ"), [])
        self.assertIsNone(trace)

    def test_source_edit_changes_generated_instruction_trace_and_cache(self):
        with TemporaryDirectory() as temp:
            tmp = Path(temp)
            for filename in ("greek-letters.json","greek-reading-evidence.json"):
                shutil.copy2(CORPUS/filename,tmp/filename)
            path = tmp/"greek-reading-evidence.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["records"][0]["guide"] += "在每个下标前保持同样的双元音。"
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            u = row("phi 一。")
            original = native_sentence.compile_request(u,"doubao",None,"-8%")[0]
            with patch.object(native_sentence,"GreekReadingIndex",return_value=GreekReadingIndex(tmp)):
                changed = native_sentence.compile_request(u,"doubao",None,"-8%")[0]
            self.assertNotEqual(original["reading_evidence"]["corpus_sha256"], changed["reading_evidence"]["corpus_sha256"])
            self.assertNotEqual(original["body"]["voice_settings"], changed["body"]["voice_settings"])
            self.assertNotEqual(content_hash(original), content_hash(changed))
