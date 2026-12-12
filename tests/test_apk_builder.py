"""APK pipeline tests. Real build is skipped when the Android SDK is missing."""
import os,sys,tempfile,unittest,zipfile
from unittest.mock import patch
sys.path.insert(0,os.path.dirname(os.path.dirname(__file__)))
from engine import apk_builder
from engine.tools import ToolExecutor

MANIFEST='''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="com.example.apktest"><application android:label="Test"><activity android:name=".MainActivity" android:exported="true"><intent-filter><action android:name="android.intent.action.MAIN"/><category android:name="android.intent.category.LAUNCHER"/></intent-filter></activity></application></manifest>'''
JAVA='''package com.example.apktest; import android.app.Activity; import android.os.Bundle; import android.widget.TextView; public class MainActivity extends Activity { public void onCreate(Bundle b) { super.onCreate(b); TextView t=new TextView(this); t.setText("Hello"); setContentView(t); } }'''
class ApkTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.root=self.tmp.name
  self.project=os.path.join(self.root,'project'); os.makedirs(os.path.join(self.project,'src','com','example','apktest'))
  with open(os.path.join(self.project,'AndroidManifest.xml'),'w') as f:f.write(MANIFEST)
  with open(os.path.join(self.project,'src','com','example','apktest','MainActivity.java'),'w') as f:f.write(JAVA)
 def tearDown(self): self.tmp.cleanup()
 def test_missing_requirements_are_reported(self):
  with patch.object(apk_builder,'discover',return_value={'ready':False,'missing':['d8','Android SDK android.jar']}):
   with self.assertRaisesRegex(apk_builder.ApkBuildError,'d8.*android.jar'):
    apk_builder.build(self.project,os.path.join(self.root,'out.apk'),os.path.join(self.root,'keys'))
 def test_path_escape_rejected(self):
  x=ToolExecutor(self.root,{})
  self.assertFalse(x.execute('build_android_apk',{'project_dir':'/../../etc'})['ok'])
  self.assertFalse(x.execute('build_android_apk',{'project_dir':'project','output_name':'bad name.apk'})['ok'])
 def test_project_symlinks_rejected(self):
  os.symlink('/tmp',os.path.join(self.project,'assets'))
  with self.assertRaisesRegex(apk_builder.ApkBuildError,'Symlinks'):
   apk_builder._files_beneath(self.project,'assets')
 @unittest.skipUnless(apk_builder.discover()['ready'],'Android toolchain not installed')
 def test_real_apk_signatures_and_key_reuse(self):
  keydir=os.path.join(self.root,'keys'); out1=os.path.join(self.root,'first.apk');out2=os.path.join(self.root,'second.apk')
  a=apk_builder.build(self.project,out1,keydir); b=apk_builder.build(self.project,out2,keydir)
  self.assertEqual(a['certificate_sha256'],b['certificate_sha256'])
  self.assertEqual(a['signatures'],{'v1':True,'v2':True,'v3':True})
  with zipfile.ZipFile(out1) as z:
   self.assertIn('AndroidManifest.xml',z.namelist());self.assertIn('classes.dex',z.namelist())
  self.assertFalse(any('signing.p12' in name or name.endswith('password') for name in zipfile.ZipFile(out1).namelist()))
if __name__=='__main__': unittest.main()
