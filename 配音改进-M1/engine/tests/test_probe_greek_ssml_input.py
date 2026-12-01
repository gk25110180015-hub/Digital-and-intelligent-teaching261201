import unittest

from examples.m1.probe_greek_ssml_input import cases, segment


class ScreenshotProbeTests(unittest.TestCase):
    def setUp(self):
        self.cases = {c['case']: c for c in cases()}

    def test_actual_screenshot_and_control_only_change_single_factor(self):
        body = self.cases['image-ay-typed']['payload']
        self.assertEqual(body['ssml'], '<speak>其中<phoneme alphabet="ipa" ph="faɪ">φ</phoneme>表示正弦信号的初始相位。</speak>')
        self.assertEqual({k:v for k,v in body.items() if k != 'text_type'},self.cases['image-ay-untyped']['payload'])
        self.assertEqual(dict(body,ssml=body['ssml'].replace('faɪ','fiː')),self.cases['image-iy-typed']['payload'])
        self.assertEqual(body,self.cases['image-ay-typed-repeat']['payload'])

    def test_omission_and_merged_tokens_never_yield_an_invented_word_window(self):
        case = self.cases['image-ay-typed']
        def word(text,a,b):
            return {'text':text,'start_ms':a,'end_ms':b}
        tests = [([word('其中',0,250),word('表示正弦信号的初始相位。',250,2000)], 'missing_from_word_alignment'),
                 ([word('其中φ',0,450),word('表示正弦信号的初始相位。',450,2000)], 'merged_with_neighbor_in_word_alignment')]
        for words,status in tests:
            result = segment(case,words,48000)[0]
            self.assertEqual(result['status'],status)
            self.assertNotIn('samples',result)

    def test_real_latin_transcription_can_locate_greek_glyph(self):
        words = [dict(text=t,start_ms=a,end_ms=b) for t,a,b in [('其中',0,250),('phi',250,500),('表示正弦信号的初始相位。',500,2000)]]
        window = segment(self.cases['image-ay-typed'],words,48000)[0]
        self.assertEqual(window['returned_tokens'],['phi'])
        self.assertEqual(window['samples'],[6000,12000])
