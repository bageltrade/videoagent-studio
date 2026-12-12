"""Regression tests for the still-image video renderer; no API keys required."""
import os, tempfile, unittest, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from PIL import Image
from engine.tools import ToolExecutor
from engine.videogen import write_captions

class StudioUpgradeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.ws = self.tmp.name
        self.ex = ToolExecutor(self.ws, {'low_memory':'on'})
        os.makedirs(os.path.join(self.ws,'images'))
        for i in range(2):
            Image.new('RGB',(160,240),['#8a687c','#638a70'][i]).save(os.path.join(self.ws,'images',f'{i}.png'))
    def tearDown(self): self.tmp.cleanup()
    def test_presets_render_and_verify(self):
        for style,motion in [('bold','cinematic'),('clean','gentle'),('cinematic','still')]:
            r=self.ex.execute('render_video',dict(scene_images=['images/0.png','images/1.png'],scene_texts=['one two','three four'],width=160,height=240,fps=6,music=False,output_name=f'{style}.mp4',caption_style=style,motion=motion))
            self.assertTrue(r['ok'],r); self.assertEqual(r['caption_style'],style); self.assertEqual(r['motion'],motion)
            self.assertFalse(r['narration_included']); self.assertFalse(r['music_included'])
            meta=self.ex.execute('video_info',{'path':r['file']})
            self.assertEqual(meta['resolution'],'160x240'); self.assertGreater(meta['duration_sec'],0)
    def test_image_inspection(self):
        r=self.ex.execute('inspect_images',{'paths':['images/0.png','images/0.png','missing.png']})
        self.assertTrue(r['ok'],r)
        self.assertIn('low resolution',r['images'][0]['warnings'])
        self.assertIn('duplicate',r['images'][1]['warnings'][-1])
        self.assertIn('error',r['images'][2])
    def test_chunked_music(self):
        import wave
        from engine.videogen import synth_music
        p=os.path.join(self.ws,'music.wav'); synth_music(p, 2.4)
        with wave.open(p,'rb') as w:
            self.assertEqual(w.getnchannels(),2)
            self.assertEqual(w.getnframes(),int(2.4*44100))
    def test_invalid_preset(self):
        r=self.ex.execute('render_video',dict(scene_images=['images/0.png'],scene_texts=['hi'],width=160,height=240,motion='fly'))
        self.assertFalse(r['ok'])
    def test_captions_sanitize_ass_tags(self):
        path=os.path.join(self.ws,'x.ass'); write_captions(path,['hello {\\pos(0,0)} world'],2,0,160,240)
        with open(path) as f: data=f.read()
        self.assertNotIn('{\\pos',data)
if __name__=='__main__': unittest.main()
