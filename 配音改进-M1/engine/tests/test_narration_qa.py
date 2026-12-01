import unittest
from handwriting_board.narration_qa import subtitle_checks


class SubtitleAuditTests(unittest.TestCase):
    def test_samples_define_every_cue(self):
        group={"utterances":[dict(utterance_id="u",audio_sample_start=11520,
                                  audio_sample_count=24000,subtitle_text="f 撇 x")]}
        correct="1\n00:00:00,480 --> 00:00:01,480\nf 撇 x\n"
        subtitle_checks(correct,group,24000)
        for bad in (correct.replace("00,480","00,580"),correct.replace("撇",""),correct+"\n"+correct):
            with self.assertRaises(ValueError):
                subtitle_checks(bad,group,24000)
