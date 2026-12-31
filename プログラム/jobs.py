"""ゲームのファイルを読む部品（別のプロセスで動く）。ゲームのファイルは読むだけで、書きかえない。"""
import os, re, sys, json, struct, hashlib, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import UnityPy
B = os.environ.get('BA_B', '')
safe = lambda n: re.sub(r'[^\w.\- ()]', '_', n)
fsafe = lambda s: re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', s).strip(' .') or '_'
IDX = None

def idx():
    global IDX
    if IDX is None: IDX = json.load(open(os.environ['BA_CAB'], encoding='utf-8'))
    return IDX

# ---------- 目録 ----------
def media_catalog(r):
    """MediaPatch の目録 → [(パス, 大きさ, crc)]"""
    b = open(os.path.join(r, 'Catalog', 'MediaCatalog.bytes'), 'rb').read(); p = 5
    def s():
        nonlocal p
        n, = struct.unpack_from('<i', b, p); p += 4
        if n == -1: return None
        if n < 0: p += 4; n = ~n; v = b[p:p+n].decode('utf-8'); p += n
        else: v = b[p:p+2*n].decode('utf-16le'); p += 2*n
        return v
    out = []
    for _ in range(struct.unpack_from('<i', b, 1)[0]):
        s(); assert b[p] == 7, '目録の形が変わっています'; p += 1
        path, _n = s(), s(); size, crc = struct.unpack_from('<qq', b, p); p += 22
        out.append((path.replace('\\', '/'), size, crc))
    assert p == len(b), '目録の形が変わっています'
    return out

def cab_names(path):
    """UnityFS のバンドルに入っている部品の名前"""
    import lz4.block
    def cstr(b, p): e = b.index(b'\0', p); return b[p:e].decode(), e + 1
    with open(path, 'rb') as f:
        h = f.read(256); sig, p = cstr(h, 0); assert sig == 'UnityFS'
        ver, = struct.unpack_from('>I', h, p); p += 4; _, p = cstr(h, p); _, p = cstr(h, p)
        size, csz, usz, flags = struct.unpack_from('>qIII', h, p); p += 20
        if ver >= 7: p = (p + 15) & ~15
        if flags & 0x80: f.seek(-csz, 2)
        else: f.seek(p)
        raw = f.read(csz)
    info = raw if flags & 0x3f == 0 else lz4.block.decompress(raw, uncompressed_size=usz)
    q = 16; n, = struct.unpack_from('>i', info, q); q += 4 + n * 10; n, = struct.unpack_from('>i', info, q); q += 4; out = []
    for _ in range(n): q += 20; name, q = cstr(info, q); out.append(name.lower().split('.')[0])
    return out

def ogg(d):
    """(秒, サンプリングHz, ch)"""
    q = 0; gran = 0; pk = b''; pages = 0
    while q < len(d):
        assert d[q:q+4] == b'OggS', '音のファイルが壊れています'
        g, = struct.unpack_from('<q', d, q + 6); ns = d[q+26]; ln = sum(d[q+27:q+27+ns])
        if pages < 2: pk += d[q+27+ns:q+27+ns+ln]
        if g > 0: gran = g
        q += 27 + ns + ln; pages += 1
    i = pk.find(b'\x01vorbis'); rate, = struct.unpack_from('<I', pk, i + 12)
    return gran / rate, rate, pk[i+11]

# ---------- 立ち絵の元データ ----------
def spine(a):
    group, files, out = a
    d0 = os.path.join(out, safe(group)); os.makedirs(d0, exist_ok=True); got = []
    for f in files:
        try:
            for o in UnityPy.load(f).objects:
                if o.type.name == 'TextAsset':
                    d = o.read(); s = d.m_Script; n = safe(d.m_Name)
                    open(os.path.join(d0, n), 'wb').write(s.encode('utf-8', 'surrogateescape') if isinstance(s, str) else bytes(s)); got.append(n)
                elif o.type.name == 'Texture2D':
                    d = o.read(); n = safe(d.m_Name) + '.png'; d.image.save(os.path.join(d0, n), compress_level=1); got.append(n)
        except Exception as e: got.append(f'ERROR {os.path.basename(f)}: {e!r}')
    return group, got

# ---------- 効果音 ----------
def sfx(a):
    i, n, tmp = a; out = []
    try:
        env = UnityPy.load(os.path.join(B, n)); cont = {o.path_id: p for p, o in env.container.items()}
        for o in env.objects:
            if o.type.name != 'AudioClip': continue
            d = o.read(); p = cont.get(o.path_id)
            rel = os.path.dirname(p.replace('\\', '/')) if p else 'Assets/_MX/' + '/'.join(re.split(r'-_mx', n)[0].split('-')[2:])
            s = d.samples
            for k, v in s.items():
                f = os.path.join(tmp, f'{i}_{len(out)}.wav'); open(f, 'wb').write(v)
                out.append((rel, os.path.splitext(k)[0] if len(s) > 1 else d.m_Name, f))
        return n, out, None
    except Exception as e: return n, [], repr(e)

def wav_info(f):
    h = open(f, 'rb').read(44); ch, rate = struct.unpack_from('<HI', h, 22); bps, = struct.unpack_from('<H', h, 34)
    return round((os.path.getsize(f) - 44) / (rate * ch * bps // 8), 2), rate, ch

# ---------- キャラクターごとのボイス（暗号のかかった zip） ----------
def xxh32(d):
    """xxHash32（種は 0）"""
    P1, P2, P3, P4, P5 = 2654435761, 2246822519, 3266489917, 668265263, 374761393; M = 0xFFFFFFFF
    rot = lambda x, r: ((x << r) | (x >> (32 - r))) & M
    n = len(d); p = 0
    if n >= 16:
        v = [(P1 + P2) & M, P2, 0, -P1 & M]
        while p <= n - 16:
            for i, x in enumerate(struct.unpack_from('<4I', d, p)): v[i] = rot((v[i] + x * P2) & M, 13) * P1 & M
            p += 16
        h = (rot(v[0], 1) + rot(v[1], 7) + rot(v[2], 12) + rot(v[3], 18)) & M
    else: h = P5
    h = (h + n) & M
    while p <= n - 4: h = rot((h + struct.unpack_from('<I', d, p)[0] * P3) & M, 17) * P4 & M; p += 4
    while p < n: h = rot((h + d[p] * P5) & M, 11) * P1 & M; p += 1
    h ^= h >> 15; h = h * P2 & M; h ^= h >> 13; h = h * P3 & M
    return h ^ h >> 16

def zip_pw(name):
    """zip のパスワード。ゲームと同じ決まりで、zip の名前（小文字）から作る"""
    import base64, random
    mt = [xxh32(name.lower().encode('utf-8'))]                  # 名前のハッシュを種にした乱数（メルセンヌ・ツイスタ）の、はじめの 15 バイト
    for i in range(1, 624): mt.append((1812433253 * (mt[-1] ^ (mt[-1] >> 30)) + i) & 0xFFFFFFFF)
    r = random.Random(); r.setstate((3, (*mt, 624), None))
    return base64.b64encode(b''.join(struct.pack('<I', r.getrandbits(32) >> 1) for _ in range(4))[:15])

def put(b, q):
    """b を q に入れる。前のものと違えば上書き → '新' '変' '同' / 入れられなければ None"""
    try:
        old = os.path.exists(q)
        if old and os.path.getsize(q) == len(b) and open(q, 'rb').read() == b: return '同'
        os.makedirs(os.path.dirname(q), exist_ok=True)
        with open(q + '.tmp', 'wb') as f: f.write(b)
        os.replace(q + '.tmp', q); return '変' if old else '新'      # 途中で止まっても、前のファイルがこわれない
    except OSError:
        try: os.remove(q + '.tmp')
        except OSError: pass

def voice(a):
    """ボイスの zip 1 つ → 中の音を dst に入れる（数が多いので、ここで入れる）→ (番号, [(名前, '新' '変' '同' None, 秒)], エラー)"""
    k, src, crc, name, dst = a; out = []
    try:
        import io, zlib, zipfile
        d = open(src, 'rb').read()
        if zlib.crc32(d) != crc: return k, [], 'ファイルが壊れています'
        with zipfile.ZipFile(io.BytesIO(d)) as z:
            z.setpassword(zip_pw(name)); files = []
            for i in z.infolist():                              # 全部読めてから入れる
                if i.is_dir(): continue
                try: b = z.read(i)
                except (RuntimeError, zipfile.BadZipFile, zlib.error): return k, [], '中を読めませんでした（暗号の決まりが変わったようです。このツールの新しい版が出ていないか、確かめてください）'
                n = fsafe(os.path.basename(i.filename.replace('\\', '/'))); files.append((n, b, round(ogg(b)[0], 2) if n.lower().endswith('.ogg') else ''))
        return k, [(n, put(b, os.path.join(dst, n)), sec) for n, b, sec in files], None
    except Exception as e: return k, [], repr(e)

# ---------- 3D ----------
def _used(to_glb): return sorted({idx()[c] for c in to_glb.USED if c in idx()})

def _comps(env, to_glb):
    comps = {}
    for o in env.objects:
        t = o.type.name
        if t in ('SkinnedMeshRenderer', 'MeshRenderer', 'MeshFilter'):
            try: c = o.read(); go = to_glb.rd(c.m_GameObject)
            except Exception: continue
            if go is not None: comps.setdefault(to_glb.key(go), {})[{'SkinnedMeshRenderer': 'smr', 'MeshRenderer': 'mr', 'MeshFilter': 'mf'}[t]] = c
    return comps

def _container(env, want):
    cont = []
    for fname, f in env.files.items():        # env.container は、たくさん読んだときにとても遅いので使わない
        if not want(os.path.basename(str(fname))): continue
        for sf in getattr(f, 'files', {}).values():
            for o in getattr(sf, 'objects', {}).values():
                if o.type.name == 'AssetBundle':
                    for path, info in o.read().m_Container: cont.append((path, info.asset))
    return cont

def chara3d(a):
    """キャラ 1 組 → [dict]"""
    x, tmp = a
    try:
        import glob, to_glb
        g = lambda p: glob.glob(os.path.join(glob.escape(B), p))
        files = g(f'character-{x}-_mxload-prefabs*') + g(f'character-{x}-_mxload-animatorcontrollers*') + g(f'character-{x}-_mxload-animationclips*') + g(f'cafe-characteranimation-{x}-*')
        env = UnityPy.load(*to_glb.with_deps(files, idx(), skip=re.compile(r'shader|render-pipelines|effect|audio|timeline', re.I)))
        comps = _comps(env, to_glb); clips = {}
        for o in env.objects:
            if o.type.name == 'AnimationClip':
                try: c = o.read(); clips.setdefault(c.m_Name, c)
                except Exception: pass
        pref = [(p, o) for p, o in _container(env, lambda n: '_mxload-prefabs' in n) if p.lower().endswith('.prefab')]
        main = [(p, o) for p, o in pref if os.path.splitext(os.path.basename(p))[0].lower() == x.lower()]
        if not main: main = [(p, o) for p, o in pref if not re.match(r'(cafe|echelon|strategy|fx)_', os.path.basename(p), re.I)]
        for pre in ('echelon_', 'strategy_', 'cafe_'):
            if main: break
            main = [(p, o) for p, o in pref if os.path.basename(p).lower() == f'{pre}{x}.prefab'.lower()]
        res = []; seen = set(); cl = sorted(clips.values(), key=lambda c: c.m_Name)
        for p, o in main:
            go = to_glb.rd(o)
            if go is None or go.object_reader.type.name != 'GameObject': continue
            base = re.sub(r'[<>:"/\\|?*]', '_', os.path.splitext(os.path.basename(p))[0])
            if base.lower() in (f'echelon_{x}', f'strategy_{x}', f'cafe_{x}'): base = base.split('_', 1)[1]
            if base.lower() in seen: continue
            seen.add(base.lower()); f = os.path.join(tmp, f'{x}__{base}.glb')
            own = [c for c in cl if c.m_Name.lower().startswith(base.lower()) or c.m_Name.lower().startswith(x.lower())]
            try: info = to_glb.export(go, f, comps, own or cl)
            except Exception as e: info = {'error': repr(e)}
            res.append(dict(group=x, base=base, file=f if os.path.exists(f) else None, used=_used(to_glb), **info))
        return x, res
    except Exception as e: return x, [dict(group=x, error=repr(e))]

def scene(a):
    f, dst, name = a
    try:
        import to_glb
        env = UnityPy.load(*to_glb.with_deps([f], idx(), skip=re.compile(r'shader|render-pipelines|audio|timeline', re.I))); comps = _comps(env, to_glb); roots = []
        for k, bf in env.files.items():
            if os.path.basename(str(k)) != os.path.basename(f): continue
            for sf in bf.files.values():
                for o in getattr(sf, 'objects', {}).values():
                    if o.type.name == 'Transform':
                        t = o.read()
                        if not t.m_Father.m_PathID: roots.append(t)
        info = to_glb.export(None, dst, comps, roots=roots, name=name)
        return dict(name=name, src=os.path.basename(f), file=dst if os.path.exists(dst) else None, used=_used(to_glb), **info)
    except Exception as e: return dict(name=name, src=os.path.basename(f), error=repr(e))

def props(a):
    """家具・障害物のバンドル 1 つ → まだ持っていない物だけ書き出す"""
    f, tmp, known = a; os.environ['SCENE_RULES'] = '1'
    try:
        import to_glb
        one = UnityPy.load(f); todo = {p for p, _ in _container(one, lambda n: True) if p.lower().endswith('.prefab') and os.path.splitext(os.path.basename(p))[0].lower() not in known}
        if not todo: return os.path.basename(f), []
        env = UnityPy.load(*to_glb.with_deps([f], idx(), skip=re.compile(r'shader|render-pipelines|audio|timeline', re.I))); comps = _comps(env, to_glb); res = []; seen = set()
        for p, o in _container(env, lambda n: n == os.path.basename(f)):
            if p not in todo or p.lower() in seen: continue
            seen.add(p.lower()); go = to_glb.rd(o)
            if go is None or go.object_reader.type.name != 'GameObject': continue
            b = fsafe(os.path.splitext(os.path.basename(p))[0]); dst = os.path.join(tmp, b + '.glb')
            try: info = to_glb.export(go, dst, comps)
            except Exception as e: info = {'error': repr(e)}
            res.append(dict(name=b, src=p, file=dst if os.path.exists(dst) else None, used=_used(to_glb), **info))
        return os.path.basename(f), res
    except Exception as e: return os.path.basename(f), [dict(name='?', src=os.path.basename(f), error=repr(e))]
    finally: os.environ.pop('SCENE_RULES', None)
