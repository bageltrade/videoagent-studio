"""APK pipeline tests. Real build is skipped when the Android SDK is missing."""
import os,sys,tempfile,unittest,zipfile,subprocess,shutil
from PIL import Image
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
 def test_runtime_preflight_rejects_missing_custom_view_and_manifest_class(self):
  import xml.etree.ElementTree as ET
  fake_jar=os.path.join(self.root,'android.jar')
  with zipfile.ZipFile(fake_jar,'w') as z:z.writestr('android/widget/Button.class',b'')
  cls=os.path.join(self.root,'compiled');os.makedirs(os.path.join(cls,'com','example','apktest'))
  with open(os.path.join(cls,'com','example','apktest','MainActivity.class'),'wb') as f:f.write(b'')
  layouts=os.path.join(self.project,'res','layout');os.makedirs(layouts)
  main=os.path.join(layouts,'main.xml')
  with open(main,'w') as f:f.write('<LinearLayout><com.google.android.material.floatingactionbutton.FloatingActionButton/></LinearLayout>')
  root=ET.fromstring(MANIFEST)
  with self.assertRaisesRegex(apk_builder.ApkBuildError,'Missing runtime classes.*FloatingActionButton'):
   apk_builder._runtime_class_preflight(self.project,cls,fake_jar,[],root)
  with open(main,'w') as f:f.write('<LinearLayout><Button/></LinearLayout>')
  self.assertEqual(apk_builder._runtime_class_preflight(self.project,cls,fake_jar,[],root)['status'],'passed')
  bad=ET.fromstring(MANIFEST.replace('.MainActivity','.MissingActivity'))
  with self.assertRaisesRegex(apk_builder.ApkBuildError,'MissingActivity'):
   apk_builder._runtime_class_preflight(self.project,cls,fake_jar,[],bad)
 def test_icon_generation_and_protect_existing(self):
  from engine.apk_icons import create_launcher_icons
  source=os.path.join(self.root,'logo.png');Image.new('RGBA',(400,300),(255,40,30,255)).save(source)
  result=create_launcher_icons(self.project,source,'#163b32')
  self.assertIn('@mipmap/ic_launcher',result['manifest_attributes'])
  for density,size in [('mdpi',48),('xxxhdpi',192)]:
   with Image.open(os.path.join(self.project,'res',f'mipmap-{density}','ic_launcher.png')) as im:self.assertEqual(im.size,(size,size))
  with Image.open(os.path.join(self.project,'res','mipmap-xxxhdpi','ic_launcher_foreground.png')) as im:self.assertEqual(im.size,(432,432))
  with self.assertRaisesRegex(ValueError,'already exists'):create_launcher_icons(self.project,source)
  with self.assertRaises(ValueError):create_launcher_icons(self.project,source,'not-a-color',True)
 def test_icon_tool_creates_new_project_and_rejects_escaping_source(self):
  source=os.path.join(self.root,'logo.png');Image.new('RGBA',(32,32),(10,40,70,255)).save(source)
  executor=ToolExecutor(self.root,{})
  result=executor.execute('create_android_icon',{'project_dir':'newproject','image_path':'logo.png'})
  self.assertTrue(result['ok'],result)
  self.assertTrue(os.path.isfile(os.path.join(self.root,result['file'])))
  self.assertFalse(executor.execute('create_android_icon',{'project_dir':'newproject','image_path':'logo.png'})['ok'])
  os.symlink('/etc/passwd',os.path.join(self.root,'external.png'))
  self.assertFalse(executor.execute('create_android_icon',{'project_dir':'newproject2','image_path':'external.png'})['ok'])
 def test_icon_rejects_external_symlink(self):
  from engine.apk_icons import create_launcher_icons
  source=os.path.join(self.root,'logo.png');Image.new('RGB',(32,32)).save(source)
  os.symlink('/tmp',os.path.join(self.project,'res'))
  with self.assertRaises(ValueError):create_launcher_icons(self.project,source)
 @unittest.skipUnless(apk_builder.discover()['ready'] and shutil.which('javac'),'Android toolchain and JDK needed')
 def test_real_build_with_icon_and_local_library(self):
  from engine.apk_icons import create_launcher_icons
  source=os.path.join(self.root,'logo.png');Image.new('RGBA',(128,128),(30,180,90,255)).save(source)
  create_launcher_icons(self.project,source)
  manifest=MANIFEST.replace('android:label="Test"','android:label="Test" android:icon="@mipmap/ic_launcher" android:roundIcon="@mipmap/ic_launcher_round"')
  with open(os.path.join(self.project,'AndroidManifest.xml'),'w') as f:f.write(manifest)
  libsrc=os.path.join(self.root,'Helper.java')
  with open(libsrc,'w') as f:f.write('package helper; public class Helper { public static String text() { return "from helper library"; } }')
  libclasses=os.path.join(self.root,'libclasses');os.makedirs(libclasses)
  subprocess.run(['javac','-source','8','-target','8','-d',libclasses,libsrc],check=True,capture_output=True)
  libs=os.path.join(self.project,'libs');os.makedirs(libs)
  with zipfile.ZipFile(os.path.join(libs,'helper.jar'),'w') as z:
   z.write(os.path.join(libclasses,'helper','Helper.class'),'helper/Helper.class')
  with open(os.path.join(self.project,'src','com','example','apktest','MainActivity.java'),'w') as f:f.write(JAVA.replace('t.setText("Hello")','t.setText(helper.Helper.text())'))
  out=os.path.join(self.root,'icon-lib.apk')
  r=apk_builder.build(self.project,out,os.path.join(self.root,'keys'))
  self.assertEqual(r['libraries'],1);self.assertTrue(all(r['signatures'].values()))
  report=apk_builder.inspect(out)
  self.assertEqual(report['package'],'com.example.apktest')
  self.assertTrue(all(report['signatures'].values()))
  self.assertIsNotNone(report['icon_resource'])
  self.assertEqual(report['permissions'],[])
  with zipfile.ZipFile(out) as z:
   self.assertIn('classes.dex',z.namelist()); self.assertIn(b'helper',z.read('classes.dex'))
   self.assertTrue(any('ic_launcher' in name for name in z.namelist()))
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
