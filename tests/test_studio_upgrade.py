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
    def test_verified_speech_timestamps_and_fallback(self):
        import hashlib, json
        from engine.videogen import _speech_words, caption_events
        path=os.path.join(self.ws,'speech.mp3')
        with open(path,'wb') as f: f.write(b'simulated audio')
        digest=hashlib.sha256(b'simulated audio').hexdigest()
        words=[{'text':'Hello','start':0.2,'duration':0.4}, {'text':'world','start':1.2,'duration':0.5}]
        with open(path+'.words.json','w') as f: json.dump({'version':1,'audio_sha256':digest,'words':words},f)
        verified=_speech_words(path,['Hello','world'],2.0)
        self.assertEqual(verified,words)
        events=caption_events(['Hello','world'],2.0,.4,verified)
        self.assertAlmostEqual(events[0][0],.6)
        self.assertAlmostEqual(events[1][0],1.6)
        self.assertIsNone(_speech_words(path,['different words'],2.0))
        with open(path,'ab') as f: f.write(b'changed')
        self.assertIsNone(_speech_words(path,['Hello','world'],2.0))
    def test_render_exports_srt_and_estimates_for_unmatched_audio(self):
        r=self.ex.execute('render_video',dict(scene_images=['images/0.png'],scene_texts=['Hello world'],width=160,height=240,fps=6,music=False,output_name='subtitled.mp4'))
        self.assertTrue(r['ok'],r)
        self.assertEqual(r['caption_timing'],'estimated from word counts')
        self.assertEqual(r['subtitle_file'],'videos/subtitled.srt')
        with open(os.path.join(self.ws,r['subtitle_file'])) as f: self.assertIn('Hello world',f.read())
        self.assertIn('videos/subtitled.srt',r['files'])
    def test_default_camera_is_stationary(self):
        import subprocess
        import numpy as np
        from engine.videogen import FFMPEG
        # Use a detailed image so motion would produce a measurable difference.
        pattern=np.zeros((240,160,3),dtype=np.uint8)
        yy,xx=np.indices((240,160)); pattern[:,:,0]=(xx*7+yy*3)%256; pattern[:,:,1]=(xx*2+yy*5)%256
        Image.fromarray(pattern).save(os.path.join(self.ws,'images','pattern.png'))
        r=self.ex.execute('render_video',dict(scene_images=['images/pattern.png'],scene_texts=['steady'],width=160,height=240,fps=12,music=False,captions=False,output_name='steady.mp4'))
        self.assertTrue(r['ok'],r); self.assertEqual(r['motion'],'still')
        path=os.path.join(self.ws,r['file'])
        data=subprocess.check_output([FFMPEG,'-v','error','-i',path,'-vf','fps=1','-f','rawvideo','-pix_fmt','rgb24','-'])
        frames=np.frombuffer(data,dtype=np.uint8).reshape((-1,240,160,3))
        diff=np.abs(frames[0].astype(np.int16)-frames[1].astype(np.int16)).mean()
        shifted=np.abs(frames[0][:,1:].astype(np.int16)-frames[1][:,:-1].astype(np.int16)).mean()
        self.assertLess(diff, shifted * .4, 'static frames differ more than expected from compression')
    def test_invalid_preset(self):
        r=self.ex.execute('render_video',dict(scene_images=['images/0.png'],scene_texts=['hi'],width=160,height=240,motion='fly'))
        self.assertFalse(r['ok'])
    def test_captions_sanitize_ass_tags(self):
        path=os.path.join(self.ws,'x.ass'); write_captions(path,['hello {\\pos(0,0)} world'],2,0,160,240)
        with open(path) as f: data=f.read()
        self.assertNotIn('{\\pos',data)
if __name__=='__main__': unittest.main()
