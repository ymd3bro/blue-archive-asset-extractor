"""はじめの準備: 画面（exe）がダウンロードして確かめた部品を、この python に入れる。  準備.py 部品のフォルダ"""
import os, sys, zipfile, tarfile, shutil, importlib, compileall
SRC = sys.argv[1]; PY = os.path.dirname(sys.executable); SP = os.path.join(PY, 'Lib', 'site-packages'); os.makedirs(SP, exist_ok=True)

def put(rel, data):
    rel = rel.replace('\\', '/'); assert not rel.startswith('/') and '..' not in rel.split('/') and ':' not in rel, rel
    q = os.path.join(SP, *rel.split('/')); os.makedirs(os.path.dirname(q), exist_ok=True)
    with open(q, 'wb') as f: f.write(data)

for f in sorted(os.listdir(SRC)):
    p = os.path.join(SRC, f)
    if f.startswith('msvc_runtime'):                            # Visual C++ の部品。入っていない PC のために、python.exe のとなりに置く
        with zipfile.ZipFile(p) as z:
            for n in z.namelist():
                if n.endswith('/data/msvcp140.dll'): open(os.path.join(PY, 'msvcp140.dll'), 'wb').write(z.read(n))
                elif n.endswith('/licenses/LICENSE'): put('msvc_runtime_LICENSE.txt', z.read(n))
        assert os.path.exists(os.path.join(PY, 'msvcp140.dll'))
    elif f.endswith('.whl'):
        with zipfile.ZipFile(p) as z:
            for n in z.namelist():
                if n.endswith('/'): continue
                a = n.split('/')
                if a[0].endswith('.data'):
                    if a[1] not in ('purelib', 'platlib'): continue
                    n = '/'.join(a[2:])
                put(n, z.read(n if not a[0].endswith('.data') else '/'.join(a)))
    elif f.endswith('.tar.gz'):
        with tarfile.open(p) as t:
            for m in t.getmembers():
                a = m.name.split('/')
                if m.isfile() and len(a) > 2 and a[1] == 'tpk_ar': put('/'.join(a[1:]), t.extractfile(m).read())
                elif m.isfile() and a[1:] == ['LICENSE']: put('tpk_ar_LICENSE.txt', t.extractfile(m).read())
    elif f.endswith('.js'): shutil.copyfile(p, os.path.join(PY, f))
print('部品を入れました。動くか確かめています…', flush=True)
compileall.compile_dir(SP, quiet=2, workers=1)                 # 毎回の始まりを速くする
importlib.invalidate_caches()
for m in ('numpy', 'PIL.Image', 'lz4.block', 'brotli', 'texture2ddecoder', 'etcpak', 'astc_encoder', 'tpk_ar', 'certifi', 'fmod_toolkit', 'UnityPy', 'UnityPy.UnityPyBoost'): importlib.import_module(m)
import pyfmodex
print('準備ができました。')
