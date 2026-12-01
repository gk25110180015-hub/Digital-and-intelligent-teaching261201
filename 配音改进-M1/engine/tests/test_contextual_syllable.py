"""Regression tests for within-window contextual /faɪ/ adaptation."""
import importlib.util
import json
import unittest

import numpy as np

from handwriting_board.contextual_syllable import adapt_syllable


SR=24000


def vowel(f0, duration):
    t=np.arange(round(duration*SR))/SR
    # Fixed formants leave the source frequency and the tract response separable.
    wave=np.zeros(len(t))
    for n in range(1,25):
        hz=n*f0
        weight=.05+np.exp(-((hz-720)/210)**2)+.8*np.exp(-((hz-1730)/240)**2)
        wave+=(weight/n)*np.sin(2*np.pi*hz*t)
    return np.rint(11000*wave/max(abs(wave))).astype("<i2")


class VoiceWindowTests(unittest.TestCase):
    def test_format_rejected_before_processing(self):
        bad=np.zeros(12000,np.float32)
        with self.assertRaisesRegex(ValueError,"signed 16-bit"):
            adapt_syllable(bad,bad,bad,bad)

    @unittest.skipUnless(importlib.util.find_spec("parselmouth"),"Praat optional speech dependency")
    def test_local_pitch_and_fixed_length_repeatability(self):
        rng=np.random.default_rng(6)
        fric=rng.normal(0,300,round(.08*SR)).astype("<i2")
        donor=np.r_[fric,vowel(183,.34)]
        left=vowel(222,.38)
        right=vowel(255,.38)
        native=np.r_[fric,vowel(241,.39)]
        saved=donor.copy()
        result,info=adapt_syllable(donor,left,right,native)
        repeated,info2=adapt_syllable(donor,left,right,native)
        self.assertEqual(result.dtype,np.int16)
        self.assertEqual(len(result),len(native))
        np.testing.assert_array_equal(donor,saved)
        np.testing.assert_array_equal(result,repeated)
        self.assertEqual(info,info2)
        json.dumps(info,allow_nan=False)
        self.assertLess(abs(info["output_f0_hz"]-241),10)
        self.assertGreater(info["end_sample"],len(native)-int(.035*SR))
        self.assertLess(info["onset_sample"],int(.025*SR))
        self.assertGreater(np.std(result[:int(.05*SR)]),60)

    @unittest.skipUnless(importlib.util.find_spec("parselmouth"),"Praat optional speech dependency")
    def test_unvoiced_reference_returns_a_clear_failure(self):
        voiced=vowel(205,.45)
        silence=np.zeros_like(voiced)
        with self.assertRaisesRegex(ValueError,"reliable voiced"):
            adapt_syllable(voiced,silence,voiced,voiced)
