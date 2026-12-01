import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

from handwriting_board import native_sentence as native
from handwriting_board.narration_audio import content_hash, synthesize
from handwriting_board.reading_retrieval import (
    GREEK_CMU_PHI_PROFILE, GREEK_GLYPH_SSML_PROFILE, GREEK_SSML_PROFILE, enable_reading_retrieval,
)
from handwriting_board.storage import read, save


def cue(text, **values):
    return {"id":"test-ssml", "spoken_text":text, "tts_text":text, **values}


class DoubaoGreekSSML(unittest.TestCase):
    def test_cmu_phi_reproduces_four_endpoint_and_payload_receipts(self):
        from examples.m1.revise_lesson import SCRIPT
        # Hash exact archived URL and JSON objects; no API or external asset is required.
        archived = {
            "p1_07": "9252a653fb400c283891c36f5a69bd87c1152f8beff7e6920b3c2dfc923a181d",
            "p1_09": "0e2a10871786b29ddeaedc57725dfa051ed03e82f8ba5d7516e4e1abefca412f",
            "p1_13": "be6cb21e57b4946e896bea9eb0b682a479068c2cb666488de4247e629b049da3",
            "p1_16": "8f728d4f15237a1611979f26b0cf43a7d34fd6d6e442b2b2bb4e04fa1e42d22d",
        }
        for uid,sha in archived.items():
            text="".join(chunk for _,chunk in SCRIPT[uid][2])
            unit=cue(text)
            enable_reading_retrieval([unit])
            self.assertEqual(unit["doubao_greek_ssml"],GREEK_CMU_PHI_PROFILE)
            req,_,_=native.compile_request(unit,"doubao",None,"-8%")
            identity=native.request_identity(req,"doubao")
            self.assertEqual(content_hash(identity["request"]),sha,uid)
            record=req["greek_ssml_evidence"]["phi_reading_record"]
            self.assertEqual((record["id"],record["cmu"],record["phonemes"]),("phi/en-fai","F AY1","faɪ"))
            self.assertEqual(req["body"]["voice_settings"]["instructions"],[native.STYLE,record["guide"]])

    def test_cmu_profile_changes_only_phi_and_omits_guide_in_alpha_only_sentence(self):
        u=cue("取 Φ 一、α 和 phi 二。",doubao_greek_ssml=GREEK_CMU_PHI_PROFILE)
        req,_,_=native.compile_request(u,"doubao",None,"-8%")
        tags=ElementTree.fromstring(req["body"]["ssml"])
        self.assertEqual([(t.get("alphabet"),t.get("ph"),t.text) for t in tags],
                         [("cmu","F AY1","phi"),("ipa","ˈælfə","alpha"),("cmu","F AY1","phi")])
        default=dict(u,doubao_greek_ssml=GREEK_SSML_PROFILE)
        self.assertNotEqual(native.reading_hash(u,"doubao"),native.reading_hash(default,"doubao"))
        req,_,_=native.compile_request(cue("取 α。",doubao_greek_ssml=GREEK_CMU_PHI_PROFILE),"doubao",None,"-8%")
        self.assertNotIn("phi_reading_record",req["greek_ssml_evidence"])
        self.assertEqual(req["body"]["voice_settings"]["instructions"],[native.STYLE])

    def test_explicit_glyph_receipt_retains_nominal_window_without_publishing_phonetic_anchor(self):
        u=cue("取 phi 一。", doubao_greek_ssml=GREEK_GLYPH_SSML_PROFILE)
        req,_,_=native.compile_request(u,"doubao",None,"-8%")
        self.assertIn('ph="faɪ">φ</phoneme>',req["body"]["ssml"])
        production=dict(u,doubao_greek_ssml=GREEK_SSML_PROFILE)
        self.assertNotEqual(native.reading_hash(u,"doubao"),native.reading_hash(production,"doubao"))
        words=[dict(text=w,start_ms=a,end_ms=b,source="provider") for w,a,b in
               [("取",0,20),("φ",100,130),("一。",260,290)]]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"cache").mkdir()
            with patch.object(native.doubao,"synthesize",return_value=(b"\x22\x01"*7200,words)):
                entry=native.cached_sentence(root,root/"cache",u,"doubao",None,"-8%","school")
        self.assertEqual(entry["provider_text_check"]["status"],"matched")
        self.assertEqual(entry["events"],[])
        self.assertEqual(entry["alignment_status"],"nominal_glyph_window_unfit_for_anchor")
        word,=entry["pronunciation_mappings"][0]["returned_words"]
        self.assertEqual([word["start_ms"],word["end_ms"]],[100,130])

    def test_bundle_distinguishes_capability_from_the_actual_ssml_utterances(self):
        rows=[cue("看 phi 一。"), cue("写积分范围。",id="plain")]
        enable_reading_retrieval(rows)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            save(root/"narration/plan.json", dict(board_revision="revision",reading_profile="course",utterances=rows))
            with patch.object(native.doubao,"synthesize",return_value=(b"\x22\x01"*2400, [])):
                bundle=synthesize(root,provider="doubao")
            self.assertTrue(bundle["capabilities"]["supports_ssml"])
            self.assertEqual(bundle["capabilities"]["ssml_utterance_ids"],["test-ssml"])
            self.assertFalse(bundle["capabilities"]["supports_word_boundaries"])

    def test_authoring_auto_marks_only_greek_occurrences_and_keeps_archives(self):
        new, ordinary, old_pin = cue("取 φ。"), cue("积分与 alphabetic。"), cue("观察 phi 一。", selected_same_voice_repair={})
        explicit=cue("观察 Φ 和 α。",doubao_greek_ssml=GREEK_SSML_PROFILE)
        explicit_hash=native.reading_hash(explicit,"doubao")
        mixed=cue(r"比较 \varphi、Ω 和 phi。")
        only_theta=cue("取 θ。")
        old_pin_snapshot=dict(old_pin)
        enable_reading_retrieval([new, ordinary, old_pin, explicit, mixed, only_theta])
        self.assertEqual(new["doubao_greek_ssml"], GREEK_CMU_PHI_PROFILE)
        self.assertEqual(mixed["doubao_greek_ssml"], GREEK_CMU_PHI_PROFILE)
        self.assertEqual(only_theta["doubao_greek_ssml"], GREEK_SSML_PROFILE)
        self.assertEqual(explicit["doubao_greek_ssml"], GREEK_SSML_PROFILE)
        self.assertEqual(native.reading_hash(explicit,"doubao"),explicit_hash)
        self.assertNotIn("doubao_greek_ssml", ordinary)
        self.assertEqual(old_pin,old_pin_snapshot)
        legacy = {k:v for k,v in new.items() if k != "doubao_greek_ssml"}
        self.assertIn("text", native.compile_request(legacy, "doubao", None, "-8%")[0]["body"])
        self.assertNotEqual(native.reading_hash(new, "doubao"), native.reading_hash(legacy, "doubao"))
        self.assertEqual(native.compile_request(new, "qwen", None, "-8%"), native.compile_request(legacy, "qwen", None, "-8%"))
        self.assertEqual(native.reading_hash(new,"qwen"), native.reading_hash(legacy,"qwen"))
        with self.assertRaisesRegex(ValueError, "pinned"):
            native.compile_request(dict(new, selected_same_voice_repair={}), "doubao", None, "-8%")

    def test_normal_plan_entry_selects_cmu_phi_and_ipa_for_other_math(self):
        from handwriting_board.narration_plan import plan
        from handwriting_board.pipeline import approve,create_project
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            source=root/"Greek.md"
            source.write_text(r"下限是 $\varphi_1(x)$，角度记为 $\theta$。",encoding="utf8")
            project=create_project([source],root/"new")
            approve(project,["all"])
            published=plan(project.parent)
            self.assertEqual(read(project.parent/"narration/plan.json"),published)
        modes={u["spoken_text"]:u["doubao_greek_ssml"] for u in published["utterances"] if "doubao_greek_ssml" in u}
        self.assertEqual(modes,{"phi 一 x。":GREEK_CMU_PHI_PROFILE, "theta。":GREEK_SSML_PROFILE})

    def test_migration_removes_pins_only_in_the_new_project_and_replays_explicit_glyph(self):
        from examples.m1.native_greek_edition import inspect_markup,prepare
        rows=[cue("取 φ。",selected_same_voice_repair={"record_sha256":"a"*64}),
              cue("取 Φ。",id="explicit",doubao_greek_ssml=GREEK_GLYPH_SSML_PROFILE)]
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/"old"
            output=Path(tmp)/"new"
            plan=dict(board_revision="rev",utterances=rows)
            save(source/"narration/plan.json",plan)
            save(source/"narration/audio_bundle.json",dict(board_revision="rev",provider_mode="doubao"))
            prepare(source,output)
            self.assertEqual(read(source/"narration/plan.json"),plan)
            saved=read(output/"narration/plan.json")
            self.assertEqual(saved["default_provider"],"doubao")
            migrated=saved["utterances"]
        self.assertEqual([u["doubao_greek_ssml"] for u in migrated],[GREEK_CMU_PHI_PROFILE,GREEK_GLYPH_SSML_PROFILE])
        self.assertNotIn("selected_same_voice_repair",migrated[0])
        req,_,_=native.compile_request(migrated[1],"doubao",None,"-8%")
        annotations=inspect_markup(migrated[1]["spoken_text"],req["greek_ssml_evidence"]["query_spans"],
                                   req["body"],migrated[1]["id"],GREEK_GLYPH_SSML_PROFILE)
        self.assertEqual(annotations[0]["surface"],"Φ")

    def test_scoped_ipa_glyphs_pinyin_alias_and_entities_in_one_sentence(self):
        text = r'量 < 2 & phi 一、Φ 二、\Omega，累次积分记作 X。'
        controls = []
        for term,kind,value in (("累次积分","pinyin","lei3 ci4 ji1 fen1"), ("X","alias",'A<&"B')):
            start = text.index(term)
            controls.append(dict(start=start, end=start+len(term), text=term, kind=kind, value=value))
        u = cue(text, native_controls=controls, doubao_greek_ssml=GREEK_SSML_PROFILE)
        req, _, rules = native.compile_request(u, "doubao", None, "-8%")
        body = req["body"]
        self.assertNotIn("text", body)
        self.assertNotIn("input", body)
        self.assertNotIn("greek_ssml_evidence", body)
        self.assertEqual(body["voice_settings"]["instructions"],[native.STYLE])
        doc = ElementTree.fromstring(body["ssml"])
        self.assertEqual([n.text for n in doc], ["phi", "phi", "omega", "累次积分", "X"])
        self.assertEqual([n.get("ph") for n in doc][:3], ["faɪ", "faɪ", "ˈəʊmɪɡə"])
        self.assertEqual(doc[3].attrib, {"alphabet":"py", "ph":"lei3 ci4 ji1 fen1"})
        self.assertEqual(doc[4].get("alias"), 'A<&"B')
        self.assertEqual("".join(doc.itertext()), '量 < 2 & phi 一、phi 二、omega，累次积分记作 X。')
        terms=req["greek_ssml_evidence"]["query_spans"]
        self.assertEqual([r["source_id"] for r in terms], ["course-chart"]*3)
        self.assertEqual([r["glyph"] for r in terms], ["φ","Φ","Ω"])
        self.assertEqual([r["ssml_surface"] for r in terms], ["phi","phi","omega"])
        mappings = native.rule_positions(text, rules, body, None)
        for item, tag in zip(mappings, doc):
            self.assertEqual(item["request_field"],"ssml")
            a,b=item["request_span"]
            self.assertEqual(ElementTree.fromstring(body["ssml"][a:b]).attrib,tag.attrib)
        with self.assertRaisesRegex(ValueError, "overlapping"):
            bad=[dict(start=text.index("phi")+1,end=text.index("phi")+2,text="h",kind="alias",value="bad")]
            native.compile_request(dict(u,native_controls=bad),"doubao",None,"-8%")

    def test_cache_maps_raw_glyph_and_split_word_independently(self):
        u=cue("下限 phi 一，上限 φ 二。",doubao_greek_ssml=GREEK_SSML_PROFILE)
        rendered="下限φ一，上限φ二。"
        word_labels=["下","限","φ","一，","上","限","p","hi","二。"]
        words=[dict(text=w,start_ms=i*10,end_ms=(i+1)*10,source="provider") for i,w in enumerate(word_labels)]
        def service(req,*,alignment_receipt):
            alignment_receipt.append({"text":rendered, "words":[], "phonemes":[]})
            return b"\x19\x02"*4800, words
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = root / "cache"
            cache.mkdir()
            with patch.object(native.doubao,"synthesize",side_effect=service) as api:
                first = native.cached_sentence(root,cache,u,"doubao",None,"-8%","school")
                replay = native.cached_sentence(root,cache,u,"doubao",None,"-8%","school")
                api.assert_called_once()
            self.assertEqual(first["alignment_status"], "provider_events")
            self.assertEqual(first["provider_text_check"], {"status":"matched","text":rendered})
            self.assertEqual([e["text"] for e in first["events"]],["下","限","phi","一","上","限","φ","二"])
            p,q=first["pronunciation_mappings"]
            self.assertEqual([w["text"] for w in p["returned_words"]], ["φ"])
            self.assertEqual([w["text"] for w in q["returned_words"]], ["p","hi"])
            self.assertEqual(first["events"][-2]["spoken_span"],[u["spoken_text"].index("φ"),u["spoken_text"].index("φ")+1])
            self.assertTrue(replay["cache_hit"])
            self.assertEqual(replay["reading_hash"], first["reading_hash"])
            native.check_published_reading(u,replay,"doubao")
            with self.assertRaisesRegex(ValueError,"Stale"):
                native.check_published_reading(cue(u["spoken_text"]),replay,"doubao")
            meta=read(cache/"native"/(replay["cache_key"]+".json"))
            self.assertEqual(meta["provider_metadata"]["alignment_segments"][0]["phonemes"],[])
        words[6]["text"]="omega"
        _,_,rules=native.compile_request(u,"doubao",None,"-8%")
        self.assertEqual(native.mapped_events(u["spoken_text"],rules,{"alignment_events":words},.2),
                         ([],"unmapped_provider_events"))


if __name__ == "__main__":
    unittest.main()
