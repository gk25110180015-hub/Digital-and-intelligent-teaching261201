import unittest
import numpy as np

from examples.m1.extract_phi_donors import SR, locate
from examples.m1.repair_phi import patch_pcm


class PinnedSyllableTests(unittest.TestCase):
    def test_donor_needs_frication_and_distinct_voiced_nucleus(self):
        rng=np.random.default_rng(730)
        vowel=lambda n: (4500*np.sin(2*np.pi*210*np.arange(n)/SR)).astype("<i2")
        noise=rng.normal(0,600,2400).astype("<i2")
        compound=np.r_[vowel(4800),noise,vowel(7200),np.zeros(1200,"<i2")]
        lo,hi,evidence=locate(compound,True)
        self.assertLess(lo,7200)
        self.assertGreater(hi,13500)
        self.assertGreaterEqual(evidence["voiced_frame_count"],12)
        with self.assertRaisesRegex(ValueError,"vowels"):
            locate(noise,True)

    def inputs(self, donor_length):
        source=np.rint(3000*np.sin(2*np.pi*190*np.arange(SR)/SR)).astype("<i2")
        donor=np.rint(2200*np.sin(2*np.pi*215*np.arange(donor_length)/SR)).astype("<i2")
        events=[{"text":"读","spoken_span":[0,1],"start_s":0,"end_s":.15},
                {"text":"phi","spoken_span":[1,4],"start_s":.25,"end_s":.35},
                {"text":"一","spoken_span":[4,5],"start_s":.6,"end_s":.8}]
        windows=[{"spoken_span":[1,4],"replacement_samples":[4800,12000]}]
        return source,donor,events,windows

    def test_full_vowel_preserved_when_window_is_too_short(self):
        src,donor,original,windows=self.inputs(9500)
        out,events,proof=patch_pcm(src,donor,original,windows)
        delta=9500-7200
        self.assertEqual(len(out)-len(src),delta)
        self.assertEqual(proof[0]["actual_inserted_syllable_samples"],[4800,14300])
        np.testing.assert_array_equal(out[14300:],src[12000:])
        self.assertAlmostEqual(events[2]["start_s"],original[2]["start_s"]+delta/SR)
        self.assertEqual(events[1]["timing_source"],"term_pcm_splice")

    def test_unrelated_samples_identical_and_reject_neighbors(self):
        src,donor,events,windows=self.inputs(6400)
        out,updated,_=patch_pcm(src,donor,events,windows)
        self.assertEqual(len(out),len(src))
        self.assertEqual(updated[2],events[2])
        np.testing.assert_array_equal(out[:4800],src[:4800])
        np.testing.assert_array_equal(out[12000:],src[12000:])
        windows[0]["replacement_samples"][0]=10
        with self.assertRaisesRegex(ValueError,"another service token"):
            patch_pcm(src,donor,events,windows)
