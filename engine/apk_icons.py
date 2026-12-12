"""Create legacy and adaptive Android launcher icon resources from a local image."""
import os, re
from PIL import Image, ImageOps, ImageDraw

DENSITIES = (('mdpi',48,108), ('hdpi',72,162), ('xhdpi',96,216), ('xxhdpi',144,324), ('xxxhdpi',192,432))


def create_launcher_icons(project, source, background='#143A35', overwrite=False):
    if not re.fullmatch(r'#[0-9a-fA-F]{6}', background):
        raise ValueError('background must be a six-digit hex color such as #143A35')
    if not os.path.isdir(project): raise ValueError('Project directory does not exist')
    project=os.path.realpath(project); res=os.path.join(project,'res')
    if os.path.islink(res) or not os.path.realpath(res).startswith(project + os.sep):
        raise ValueError('Project res directory must be inside the project and not a symlink')
    paths=[]
    for density, _, _ in DENSITIES:
        paths.extend([f'mipmap-{density}/ic_launcher.png', f'mipmap-{density}/ic_launcher_round.png', f'mipmap-{density}/ic_launcher_foreground.png'])
    paths += ['mipmap-anydpi-v26/ic_launcher.xml','mipmap-anydpi-v26/ic_launcher_round.xml','values/va_launcher_background.xml']
    for rel in paths:
        p=os.path.join(res, rel)
        parent=os.path.dirname(p)
        if os.path.islink(parent) or os.path.islink(p) or not os.path.realpath(p).startswith(project+os.sep):
            raise ValueError('Icon resources cannot be symlinks or escape the project')
        if os.path.exists(p) and not overwrite:
            raise ValueError('Icon resource already exists: '+rel+'; pass overwrite=true to replace it')
    with Image.open(source) as original:
        if original.width*original.height > 16_000_000: raise ValueError('Image exceeds 16 megapixels; resize it first for phone memory')
        original=ImageOps.exif_transpose(original)
        icon=original.convert('RGBA')
        icon.thumbnail((1024,1024),Image.Resampling.LANCZOS)
    def centered(size, content):
        canvas=Image.new('RGBA',(size,size),(0,0,0,0))
        item=ImageOps.contain(icon,(content,content),Image.Resampling.LANCZOS)
        canvas.alpha_composite(item,((size-item.width)//2,(size-item.height)//2))
        return canvas
    for density, size, fgsize in DENSITIES:
        directory=os.path.join(res,'mipmap-'+density);os.makedirs(directory,exist_ok=True)
        legacy=Image.new('RGBA',(size,size),background)
        legacy.alpha_composite(centered(size,round(size*.74)))
        legacy.save(os.path.join(directory,'ic_launcher.png'))
        mask=Image.new('L',(size,size));ImageDraw.Draw(mask).ellipse((0,0,size-1,size-1),fill=255)
        rounded=legacy.copy();rounded.putalpha(mask);rounded.save(os.path.join(directory,'ic_launcher_round.png'))
        # Android adaptive 108dp canvas, with artwork constrained to its 66dp safe zone.
        centered(fgsize,round(fgsize*66/108)).save(os.path.join(directory,'ic_launcher_foreground.png'))
    adaptive='''<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android"><background android:drawable="@color/va_launcher_background"/><foreground android:drawable="@mipmap/ic_launcher_foreground"/></adaptive-icon>'''
    directory=os.path.join(res,'mipmap-anydpi-v26');os.makedirs(directory,exist_ok=True)
    for name in ('ic_launcher.xml','ic_launcher_round.xml'):
        with open(os.path.join(directory,name),'w',encoding='utf-8') as f: f.write(adaptive)
    directory=os.path.join(res,'values');os.makedirs(directory,exist_ok=True)
    with open(os.path.join(directory,'va_launcher_background.xml'),'w',encoding='utf-8') as f:
        f.write('<resources><color name="va_launcher_background">'+background+'</color></resources>')
    return {'resources':paths, 'manifest_attributes': 'android:icon="@mipmap/ic_launcher" android:roundIcon="@mipmap/ic_launcher_round"',
            'note':'Add the returned attributes to <application> in AndroidManifest.xml; this tool does not edit the manifest.'}
