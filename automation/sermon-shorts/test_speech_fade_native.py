"""Native PCM regression for the exact speech filter used by final rendering."""
from array import array
import math
import shutil
import subprocess
import unittest

from render import speech_boundary_fade


@unittest.skipUnless(shutil.which('ffmpeg'), 'native FFmpeg required')
class NativeSpeechFadeTests(unittest.TestCase):
    def test_boundary_fades_preserve_middle_and_duration(self):
        samples = array('f')
        output = subprocess.run([
            'ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
            'sine=frequency=440:duration=2:sample_rate=48000',
            '-af', speech_boundary_fade(2), '-f', 'f32le', '-ac', '1', '-'
        ], capture_output=True, check=True, timeout=20)
        samples.frombytes(output.stdout)
        self.assertEqual(len(samples), 96000)
        def rms(begin, end):
            section = samples[round(begin * 48000):round(end * 48000)]
            return math.sqrt(sum(x*x for x in section) / len(section))
        middle = rms(.5, 1.5)
        self.assertGreater(middle, .08)
        self.assertLess(rms(0, .02), middle * .3)
        self.assertLess(rms(1.98, 2), middle * .2)
        self.assertAlmostEqual(rms(.2, .3), middle, delta=.001)


if __name__ == '__main__':
    unittest.main()
