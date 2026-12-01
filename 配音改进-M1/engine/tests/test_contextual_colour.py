"""The per-occurrence vowel colour pass must keep each accepted /f/ and timing."""
import hashlib
import importlib.util
import json
import unittest

import numpy as np

from handwriting_board.contextual_colour import match_vowel_colour


RATE = 24000


def syllable(pitch, second_formant, onset_ms):
    random = np.random.default_rng(314)
    frication = random.normal(0, 470, RATE * onset_ms // 1000)
    time = np.arange(RATE // 3) / RATE
    vowel = np.zeros_like(time)
    for harmonic in range(1, 26):
        hz = pitch * harmonic
        weight = .12 + np.exp(-((hz - 660) / 210) ** 2)
        weight += .8 * np.exp(-((hz - second_formant) / 255) ** 2)
        vowel += (weight / harmonic) * np.sin(2 * np.pi * hz * time)
    vowel = 12000 * vowel / np.max(np.abs(vowel))
    return np.rint(np.r_[frication, vowel]).astype('<i2')


@unittest.skipUnless(importlib.util.find_spec('parselmouth'), 'Praat optional speech dependency')
class ContextualColourTests(unittest.TestCase):
    def setUp(self):
        self.target = syllable(205., 1670., 110)
        self.reference = syllable(241., 1430., 45)

    def test_reproducible_pcm_and_evidence_without_changing_inputs(self):
        source = self.target.copy()
        reference = self.reference.copy()
        first, details = match_vowel_colour(source, reference)
        second, repeated = match_vowel_colour(source, reference)
        np.testing.assert_array_equal(first, second)
        np.testing.assert_array_equal(self.target, source)
        np.testing.assert_array_equal(self.reference, reference)
        self.assertEqual(first.dtype, np.dtype('<i2'))
        self.assertEqual(first.shape, self.target.shape)
        self.assertEqual(details, repeated)
        self.assertEqual(details['reference_word_pcm_sha256'], hashlib.sha256(reference.tobytes()).hexdigest())
        json.dumps(details, allow_nan=False)

    def test_preserves_initial_f_and_changes_vowel_samples(self):
        result, details = match_vowel_colour(self.target, self.reference)
        prefix = details['unchanged_prefix_samples']
        self.assertGreaterEqual(prefix, RATE * 80 // 1000)
        np.testing.assert_array_equal(result[:prefix], self.target[:prefix])
        self.assertFalse(np.array_equal(result[RATE // 5:], self.target[RATE // 5:]))

    def test_rejects_reference_without_measurable_voicing(self):
        with self.assertRaisesRegex(ValueError, 'voiced'):
            match_vowel_colour(self.target, np.zeros_like(self.reference))
