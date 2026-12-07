"""Native regression: no missing intro bed after speech tempo/delay."""
import array
import math
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which('ffmpeg'), 'native FFmpeg required')
class IntroMusicClockTests(unittest.TestCase):
    def test_delayed_speech_does_not_drop_intro_music(self):
        graph = ('[0:a]asetpts=PTS-STARTPTS,atempo=1.2,asetpts=N/SR/TB,'
                 'afade=t=in:st=0:d=0.08,adelay=2000:all=1,asetpts=N/SR/TB,apad,atrim=duration=6[s];'
                 '[1:a]asetpts=PTS-STARTPTS,volume=0.25[m];'
                 '[s][m]amix=inputs=2:duration=first:normalize=0,'
                 'aresample=async=1:first_pts=0[a]')
        data = subprocess.check_output([
            'ffmpeg','-v','error','-f','lavfi','-i','sine=frequency=1000:duration=4:sample_rate=48000',
            '-f','lavfi','-i','sine=frequency=220:duration=6:sample_rate=48000',
            '-filter_complex',graph,'-map','[a]','-f','f32le','-'], timeout=30)
        pcm = array.array('f'); pcm.frombytes(data)
        # Full second before speech begins must contain the selected music.
        intro = pcm[24000:72000]
        rms = math.sqrt(sum(v*v for v in intro)/len(intro))
        self.assertGreater(rms, .015)
        self.assertLess(rms, .03)
        self.assertAlmostEqual(len(pcm)/48000, 6, delta=.02)


if __name__ == '__main__':
    unittest.main()
