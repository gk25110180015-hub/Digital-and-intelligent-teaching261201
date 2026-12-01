import unittest

from handwriting_board.narration_render import _phrase
from handwriting_board.semantic_timing import check_observation


class SemanticTimingTests(unittest.TestCase):
    def inputs(self):
        el = {"id":"E"}
        items = {("E",key):(el,{"id":key,"object_id":key},18) for key in ("a","b")}
        bindings = [dict(element_id="E",object_ids=[key],stroke_ids=[key],policy="semantic_group") for key in ("a","b")]
        steps = [dict(binding_indices=[0],spoken_span=[1,2],anchor_text="甲"),
                 dict(binding_indices=[1],spoken_span=[3,4],anchor_text="乙")]
        utterance = dict(id="t",page_id="p",spoken_text="先甲后乙",bindings=bindings,board_steps=steps)
        events = [dict(spoken_span=[1,2],text="甲",start_s=.2,end_s=.3),
                  dict(spoken_span=[3,4],text="乙",start_s=.32,end_s=.5)]
        audio = dict(sample_rate=24000,sample_count=24000,events=events,
                     alignment_granularity="provider_word_or_character")
        return utterance,audio,items

    def test_budgets_fit_measured_points(self):
        u,a,items=self.inputs()
        rows,_=_phrase(u,a,items,0,0,50,0)
        self.assertEqual([r["start_frame"] for r in rows],[10,16])
        self.assertEqual(rows[0]["end_frame"],16)
        self.assertTrue(rows[0]["compressed_for_semantic_window"])
        self.assertEqual(rows[1]["anchor_measurement"],"provider_span")

    def test_missing_and_coarse_times_never_count_as_measured(self):
        u,a,items=self.inputs()
        a["events"]=[dict(text="先甲",spoken_span=[0,2],start_s=.1,end_s=.3)]
        rows,_=_phrase(u,a,items,0,0,50,0)
        self.assertEqual([r["anchor_measurement"] for r in rows],["phrase_estimate"]*2)
        a["events"]=[]
        rows,_=_phrase(u,a,items,0,0,50,0)
        self.assertEqual([r["anchor_measurement"] for r in rows],["phrase_estimate"]*2)

    def test_referenced_object_complete_before_observation(self):
        u,_,items=self.inputs()
        u.update(visual_policy="observe",bindings=[],board_steps=[],visible_refs=[dict(element_id="E",object_id="b")])
        with self.assertRaisesRegex(ValueError,"not fully visible"):
            check_observation(u,items,{("E","b"):51},0,24000,24000,50)
        check_observation(u,items,{("E","b"):50},0,24000,24000,50)

    def test_inconsistent_mapping_rejected(self):
        u,a,items=self.inputs()
        u["board_steps"][1]["anchor_text"]="甲"
        with self.assertRaisesRegex(ValueError,"span"):
            _phrase(u,a,items,0,0,50,0)
