"""Small Android SDK command-line build pipeline; no Gradle or shell required.

Builds simple Java/framework Android projects with a manifest, src/, optional res/
and assets/. Signing keys are stored outside session workspaces and downloads.
"""
import glob, os, re, secrets, shutil, subprocess, tempfile, zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

ANDROID = '{http://schemas.android.com/apk/res/android}'

class ApkBuildError(Exception):
    pass


def discover():
    tools = {name: shutil.which(name) for name in ('java','keytool','aapt2','d8','apksigner','ecj','javac','zipalign')}
    candidates = [os.environ.get('ANDROID_JAR','')]
    for root in (os.environ.get('ANDROID_HOME',''), os.environ.get('ANDROID_SDK_ROOT',''),
                 os.path.expanduser('~/android-sdk'), os.path.expanduser('~/Android/Sdk')):
        if root:
            jars=glob.glob(os.path.join(root,'platforms','android-*','android.jar'))
            def api_level(p):
                m=re.search(r'android-(\d+)',p)
                return int(m.group(1)) if m else -1
            candidates.extend(sorted(jars, key=api_level, reverse=True))
    jar = next((os.path.realpath(p) for p in candidates if p and os.path.isfile(p) and zipfile.is_zipfile(p)), None)
    missing = [x for x in ('java','keytool','aapt2','d8','apksigner') if not tools[x]]
    if not tools['ecj'] and not tools['javac']: missing.append('ecj or javac')
    if not jar: missing.append('Android SDK android.jar')
    return {'tools':tools,'android_jar':jar,'missing':missing, 'ready':not missing}


def _run(argv, *, env=None, cwd=None, timeout=180):
    try:
        r = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ApkBuildError(f'{os.path.basename(argv[0])} could not run: {type(exc).__name__}') from exc
    output = (r.stdout+'\n'+r.stderr).strip()
    if r.returncode: raise ApkBuildError(f'{os.path.basename(argv[0])} failed ({r.returncode}): {output[-5000:]}')
    return output


def _files_beneath(root, subdir, suffix=None):
    base = os.path.realpath(root); path = os.path.join(root,subdir)
    if os.path.islink(path): raise ApkBuildError('Symlinks in project directories are not allowed')
    if not os.path.exists(path): return []
    result=[]
    for dp, dirs, names in os.walk(path, followlinks=False):
        for d in dirs:
            if os.path.islink(os.path.join(dp,d)): raise ApkBuildError('Symlinks in project directories are not allowed')
        for name in names:
            p=os.path.join(dp,name)
            if os.path.islink(p) or not os.path.realpath(p).startswith(base+os.sep): raise ApkBuildError('Symlinks in project directories are not allowed')
            if suffix is None or name.endswith(suffix): result.append(p)
    return sorted(result)


def _signing_key(package, private_dir, tools):
    import fcntl
    root=os.path.realpath(private_dir); os.makedirs(root,mode=0o700,exist_ok=True); os.chmod(root,0o700)
    keydir=os.path.join(root,package); os.makedirs(keydir,mode=0o700,exist_ok=True); os.chmod(keydir,0o700)
    store=os.path.join(keydir,'signing.p12'); pwfile=os.path.join(keydir,'password')
    lockpath=os.path.join(keydir,'.lock')
    with open(lockpath,'a') as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        if os.path.exists(store) != os.path.exists(pwfile):
            raise ApkBuildError('Signing key is incomplete; restore the original key and password backup.')
        if not os.path.exists(store):
            pw=secrets.token_urlsafe(24)
            env={**os.environ,'VIDEOAGENT_KEY_PASS':pw}
            with tempfile.TemporaryDirectory(dir=keydir,prefix='.new-key-') as tmp:
                tmpstore=os.path.join(tmp,'new.p12')
                _run([tools['keytool'],'-genkeypair','-keystore',tmpstore,'-storetype','PKCS12',
                      '-alias','videoagent','-keyalg','RSA','-keysize','2048','-validity','10000',
                      '-dname','CN=VideoAgent local signing, O=Local development, C=US',
                      '-storepass:env','VIDEOAGENT_KEY_PASS','-keypass:env','VIDEOAGENT_KEY_PASS'],env=env)
                fd=os.open(pwfile,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
                with os.fdopen(fd,'w') as f: f.write(pw)
                os.chmod(tmpstore,0o600); os.replace(tmpstore,store)
        with open(pwfile) as f: pw=f.read().strip()
        if len(pw)<12: raise ApkBuildError('Invalid signing password file; restore your backup')
    return store,pw


def _runtime_class_preflight(project, classes_dir, android_jar, libraries, manifest_root):
    """Catch missing manifest and custom-layout classes that aapt2 does not resolve.

    Existence checks do not verify constructors, inheritance, transitive dependencies,
    themes or actual runtime behavior; device testing is still essential.
    """
    available=set()
    for source in (android_jar, *libraries):
        with zipfile.ZipFile(source) as z:
            available.update(n[:-6].replace('/','.') for n in z.namelist() if n.endswith('.class'))
    for f in _files_beneath(classes_dir,'','.class'):
        available.add(os.path.relpath(f,classes_dir)[:-6].replace(os.sep,'.'))
    package=manifest_root.get('package','')
    def resolve(name):
        if name.startswith('.'): return package+name
        if '.' not in name: return package+'.'+name
        return name
    missing=[]
    app=manifest_root.find('application')
    if app is not None:
        app_class=app.get(ANDROID+'name')
        if app_class and resolve(app_class) not in available:
            missing.append('application '+app_class)
        for tag in ('activity','service','receiver','provider'):
            for component in app.findall(tag):
                name=component.get(ANDROID+'name')
                if name and resolve(name) not in available: missing.append(f'{tag} {name}')
    for f in _files_beneath(project,'res','.xml'):
        if not os.path.basename(os.path.dirname(f)).startswith('layout'): continue
        try: layout=ET.parse(f).getroot()
        except (ET.ParseError,OSError) as exc: raise ApkBuildError('Invalid layout XML '+os.path.relpath(f,project)+': '+str(exc)) from exc
        for el in layout.iter():
            tag=el.tag.split('}',1)[-1]
            name=None
            if '.' in tag: name=tag
            elif tag=='view': name=el.get('class') or el.get(ANDROID+'class')
            elif tag=='fragment': name=el.get('class') or el.get(ANDROID+'name')
            if name and resolve(name) not in available:
                missing.append('layout '+os.path.relpath(f,project)+': '+name)
    if missing:
        details='; '.join(missing[:12])
        raise ApkBuildError('Missing runtime classes (the APK would likely crash on startup): '+details+
             '. Create the missing class or replace third-party views with Android framework widgets. JAR-only support does not merge AndroidX/AAR resources; compiling/signing alone does not prove an app works.')
    return {'status':'passed','note':'Class existence only; not a runtime or device test.'}

def inspect(path):
    """Verify signature and report manifest metadata; this is not a safety scan."""
    aapt=shutil.which('aapt2'); signer=shutil.which('apksigner')
    if not aapt or not signer: raise ApkBuildError('APK inspection needs aapt2 and apksigner')
    if not os.path.isfile(path) or not zipfile.is_zipfile(path): raise ApkBuildError('Not a readable APK')
    report=_run([signer,'verify','--verbose','--print-certs',path])
    manifest=_run([aapt,'dump','badging',path])
    def get(pattern):
        m=re.search(pattern,manifest,re.M)
        return m.group(1) if m else None
    sign={f'v{i}':bool(re.search(rf'Verified using v{i} scheme[^:]*:\s*true',report,re.I)) for i in (1,2,3)}
    cert=re.search(r'Signer #1 certificate SHA-256 digest:\s*(\S+)',report)
    return {'package':get(r"^package: name='([^']+)'"), 'label':get(r"^application-label:'([^']*)'"),
            'version_code':get(r"^package:.*?versionCode='([^']*)'"), 'min_sdk':get(r"^minSdkVersion:'([^']+)'"),
            'target_sdk':get(r"^targetSdkVersion:'([^']+)'"), 'launcher_activity':get(r"^launchable-activity: name='([^']+)'"),
            'icon_resource':get(r"^application:.*?icon='([^']+)'"),
            'permissions':re.findall(r"^uses-permission(?:-sdk-\d+)?: name='([^']+)'",manifest,re.M),
            'signatures':sign, 'certificate_sha256':cert.group(1) if cert else None,
            'bytes':os.path.getsize(path), 'note':'Signature and manifest checks only; no malware or runtime testing.'}

def build(project, output, private_dir, min_sdk=23, target_sdk=35):
    envinfo=discover()
    if not envinfo['ready']:
        raise ApkBuildError('Missing: '+', '.join(envinfo['missing'])+'. Install Termux packages and set ANDROID_JAR to a valid Android platform android.jar.')
    tools=envinfo['tools']; jar=envinfo['android_jar']; min_sdk=int(min_sdk);target_sdk=int(target_sdk)
    if not (23 <= min_sdk <= target_sdk <= 35): raise ApkBuildError('Require 23 <= min_sdk <= target_sdk <= 35')
    project=os.path.realpath(project)
    manifest=os.path.join(project,'AndroidManifest.xml')
    if not os.path.isfile(manifest) or os.path.islink(manifest): raise ApkBuildError('Project needs AndroidManifest.xml (not a symlink)')
    try: root=ET.parse(manifest).getroot()
    except (ET.ParseError,OSError) as exc: raise ApkBuildError('Invalid AndroidManifest.xml: '+str(exc)) from exc
    package=root.get('package','')
    if not re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*)+',package) or len(package)>180:
        raise ApkBuildError('Manifest requires a valid Java-style package name (e.g. com.example.app)')
    sdk=root.find('uses-sdk')
    if sdk is not None:
        for attr, expected in [('minSdkVersion',min_sdk),('targetSdkVersion',target_sdk)]:
            val=sdk.get(ANDROID+attr)
            if val and (not val.isdigit() or int(val)!=expected): raise ApkBuildError(f'Manifest {attr} must match the builder value {expected}')
    src=_files_beneath(project,'src','.java'); _files_beneath(project,'res'); _files_beneath(project,'assets')
    libs=_files_beneath(project,'libs','.jar')
    if len(libs)>10 or any(os.path.getsize(p)>20*1024*1024 or not zipfile.is_zipfile(p) for p in libs):
        raise ApkBuildError('At most 10 valid JAR libraries (20 MB each) are supported')
    for lib in libs:
        with zipfile.ZipFile(lib) as z:
            entries = z.infolist()
            if len(entries)>10000 or sum(e.file_size for e in entries)>60*1024*1024:
                raise ApkBuildError('A JAR exceeds the entry count or expanded size limit')
    if not src: raise ApkBuildError('No Java source found under project/src')
    if len(src)>500: raise ApkBuildError('At most 500 Java files are supported')
    output=os.path.abspath(output);os.makedirs(os.path.dirname(output),exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='videoagent-apk-') as temp:
        os.makedirs(os.path.join(temp,'classes'));os.makedirs(os.path.join(temp,'dex'));os.makedirs(os.path.join(temp,'generated'))
        res=os.path.join(project,'res'); assets=os.path.join(project,'assets'); compiled=os.path.join(temp,'res.zip')
        if not os.path.isdir(res) or not _files_beneath(project,'res'):
            res=os.path.join(temp,'empty-res');os.makedirs(os.path.join(res,'values'))
            with open(os.path.join(res,'values','strings.xml'),'w') as f: f.write('<resources/>')
        _run([tools['aapt2'],'compile','--dir',res,'-o',compiled])
        base=os.path.join(temp,'base.apk')
        link=[tools['aapt2'],'link','-I',jar,'--manifest',manifest,'--min-sdk-version',str(min_sdk),'--target-sdk-version',str(target_sdk),'--java',os.path.join(temp,'generated'),'-o',base]
        if os.path.isdir(assets): link += ['-A',assets]
        link.append(compiled);_run(link)
        sources=src+_files_beneath(temp,'generated','.java')
        compiler=tools['ecj'] or tools['javac']
        cmd=[compiler,'-source','1.8','-target','1.8','-proc:none','-bootclasspath',jar]
        if libs: cmd += ['-classpath',os.pathsep.join(libs)]
        cmd += ['-d',os.path.join(temp,'classes'),*sources]
        _run(cmd)
        classes=_files_beneath(temp,'classes','.class')
        if not classes: raise ApkBuildError('Java compiler produced no classes')
        preflight=_runtime_class_preflight(project,os.path.join(temp,'classes'),jar,libs,root)
        _run([tools['d8'],'--min-api',str(min_sdk),'--lib',jar,'--output',os.path.join(temp,'dex'),*classes,*libs])
        dex=glob.glob(os.path.join(temp,'dex','classes*.dex'))
        if not dex: raise ApkBuildError('d8 produced no DEX files')
        with zipfile.ZipFile(base,'a') as z:
            for f in dex: z.write(f,os.path.basename(f),compress_type=zipfile.ZIP_DEFLATED)
        if tools['zipalign']:
            aligned=os.path.join(temp,'aligned.apk'); _run([tools['zipalign'],'-f','4',base,aligned]); base=aligned
        store,pw=_signing_key(package,private_dir,tools)
        signenv={**os.environ,'VIDEOAGENT_KEY_PASS':pw}
        signed=os.path.join(temp,'signed.apk')
        _run([tools['apksigner'],'sign','--ks',store,'--ks-key-alias','videoagent','--ks-pass','env:VIDEOAGENT_KEY_PASS','--key-pass','env:VIDEOAGENT_KEY_PASS',
              '--v1-signing-enabled','true','--v2-signing-enabled','true','--v3-signing-enabled','true','--out',signed,base],env=signenv)
        report=_run([tools['apksigner'],'verify','--verbose','--print-certs','--min-sdk-version',str(min_sdk),'--max-sdk-version',str(target_sdk),signed])
        schemes={f'v{i}':bool(re.search(rf'Verified using v{i} scheme[^:]*:\s*true',report,re.I)) for i in (1,2,3)}
        if not all(schemes.values()): raise ApkBuildError('APK verification did not confirm all v1, v2 and v3 signatures: '+report[-2500:])
        fd,tmpout=tempfile.mkstemp(prefix='.apk-output-',suffix='.tmp',dir=os.path.dirname(output))
        os.close(fd)
        try:
            shutil.copyfile(signed,tmpout);os.replace(tmpout,output)
        finally:
            if os.path.exists(tmpout): os.remove(tmpout)
        cert=re.search(r'Signer #1 certificate SHA-256 digest:\s*(\S+)',report)
    return {'file':output,'package':package,'bytes':os.path.getsize(output),'min_sdk':min_sdk,'target_sdk':target_sdk,
            'signatures':schemes,'certificate_sha256':cert.group(1) if cert else None,'zipaligned':bool(tools['zipalign']), 'libraries':len(libs), 'runtime_class_check':preflight,
            'signing_note':'Locally self-signed with a persistent per-package key; back up the private key securely for updates.'}
