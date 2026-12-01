import unittest
import json
from pathlib import Path
import subprocess
import tempfile

from handwriting_board.narration_render import _publish_group, _allocate, _phrase, _word_event


class AudioPenTimingTests(unittest.TestCase):
    def test_feasible_integer_allocation_and_conflict(self):
        for n in (2,12,21,100):
            counts=_allocate([3,8,12],n,False)
            self.assertEqual(sum(counts),max(12,min(n,38)))
            self.assertTrue(all(x>=2 for x in counts))
        with self.assertRaisesRegex(ValueError,'interior word anchor'):
            _allocate([3,8,12],8,True)

    def test_repeated_words_and_merged_boundaries(self):
        utterance={'id':'u','spoken_text':'x 加 x'}
        binding={'anchor_text':'x','spoken_span':[4,5]}
        separate=[{'text':'x','start_s':0},{'text':'加','start_s':.2},{'text':'x','start_s':.5}]
        self.assertEqual(_word_event(binding,separate,utterance)['start_s'],.5)
        with self.assertRaisesRegex(ValueError,'independent service event'):
            _word_event(binding,[{'text':'x 加 x','start_s':0}],utterance)

    def test_page_entry_graphic_has_no_simultaneous_pen_and_phrase_has_silence(self):
        row={'id':'e','style':{'display_on_entry':True}}
        st={'id':'s','object_id':'o'}
        u={'id':'u','page_id':'p','bindings':[{'element_id':'e','object_ids':['o'],
                                                 'stroke_ids':['s'],'policy':'semantic_group'}]}
        a={'sample_rate':24000,'events':[],'sample_count':24000,'alignment_granularity':'phrase'}
        records,_=_phrase(u,a,{('e','s'):(row,st,9)},25,36000,25,120)
        record=records[0]
        self.assertTrue(record['display_on_entry'])
        self.assertEqual((record['start_frame'],record['end_frame']),(25,25))
        self.assertEqual(record['audio_sample_start'],36000)

    def test_publish_with_subtitles_then_without(self):
        group={"utterances":[{"audio_sample_start":0,"audio_sample_count":9600,"subtitle_text":"测试"}]}
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            board=root/"board.mp4"
            audio=root/"audio.wav"
            dest=root/"published.mp4"
            def ffmpeg(*args):
                subprocess.run(["ffmpeg","-nostdin","-loglevel","error",*args],check=True)
            ffmpeg("-f","lavfi","-i","color=c=white:s=48x32:r=25:d=0.4","-c:v","libx264",str(board))
            ffmpeg("-f","lavfi","-i","sine=f=600:r=24000:d=0.4",str(audio))
            for enabled in (True,False):
                _publish_group(board,audio,dest,group,enabled)
                streams=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams",
                                                            "-of","json",str(dest)]))["streams"]
                self.assertEqual([s["codec_type"] for s in streams],
                                 ["video","audio","subtitle"] if enabled else ["video","audio"])
                self.assertEqual(dest.with_suffix(".srt").exists(),enabled)

    def test_measured_splice_prime_keeps_its_own_anchor(self):
        binding=dict(element_id="e",object_ids=["o"],stroke_ids=["s"],policy="word_anchor",
                     spoken_span=[0,1],anchor_text="撇")
        u=dict(id="u",page_id="p",bindings=[binding],spoken_text="撇")
        event=dict(text="撇",start_s=.2,end_s=.55,timing_source="term_pcm_splice")
        a=dict(sample_rate=24000,sample_count=24000,events=[event],
               audio_anchor_source="measured_splice_and_provider",alignment_granularity="provider_word_or_phrase")
        rows,_=_phrase(u,a,{("e","s"):({"id":"e"},{"id":"s","object_id":"o"},6)},0,0,25,120)
        self.assertEqual((rows[0]["timing_source"],rows[0]["start_frame"]),("term_pcm_splice",5))
