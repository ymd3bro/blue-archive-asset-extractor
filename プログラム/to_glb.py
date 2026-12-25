"""Unity のモデル（ブルアカのバンドル）→ glTF（.glb）。骨、アニメーション、口の切り替え、シェイプキー、テクスチャも入れる。"""
import sys, os, io, re, json, struct, math
import numpy as np
import UnityPy
from UnityPy.helpers.MeshHelper import MeshHandler

def key(o): r = o.object_reader; return (r.assets_file.name, r.path_id)
USED = set()      # 書き出しで実際に読んだ部品（これが変わったら、また取り出す）
def use(o): USED.add(o.object_reader.assets_file.name.lower().split('.')[0]); return o
def rd(pp):
    try:
        if pp is None or pp.m_PathID == 0: return None
        return use(pp.read())
    except Exception: return None
def nm(x): return x if isinstance(x, str) else getattr(x, 'name', str(x))

class GLB:
    def __init__(s): s.bin = bytearray(); s.j = dict(asset={'version': '2.0', 'generator': 'ba-unity-to-glb'}, scene=0, scenes=[{'nodes': []}], nodes=[], meshes=[], materials=[], textures=[], images=[], samplers=[{'magFilter': 9729, 'minFilter': 9987}], accessors=[], bufferViews=[], skins=[], buffers=[])
    def view(s, data, target=None):
        while len(s.bin) % 4: s.bin += b'\0'
        v = {'buffer': 0, 'byteOffset': len(s.bin), 'byteLength': len(data)}
        if target: v['target'] = target
        s.bin += data; s.j['bufferViews'].append(v); return len(s.j['bufferViews']) - 1
    def acc(s, arr, typ, ct, target=None, minmax=False, norm=False):
        arr = np.ascontiguousarray(arr)
        a = {'bufferView': s.view(arr.tobytes(), target), 'componentType': ct, 'count': int(arr.shape[0]), 'type': typ}
        if norm: a['normalized'] = True
        if minmax: a['min'] = [float(x) for x in arr.reshape(arr.shape[0], -1).min(0)]; a['max'] = [float(x) for x in arr.reshape(arr.shape[0], -1).max(0)]
        s.j['accessors'].append(a); return len(s.j['accessors']) - 1
    def save(s, path):
        j = {k: v for k, v in s.j.items() if v != []}
        if s.bin: j['buffers'] = [{'byteLength': len(s.bin)}]
        if any('extensions' in m for m in j.get('materials', [])): j['extensionsUsed'] = ['KHR_materials_unlit']
        js = json.dumps(j, ensure_ascii=False, separators=(',', ':')).encode('utf-8'); js += b' ' * (-len(js) % 4)
        bn = bytes(s.bin) + b'\0' * (-len(s.bin) % 4)
        with open(path, 'wb') as f:
            f.write(struct.pack('<III', 0x46546C67, 2, 12 + 8 + len(js) + (8 + len(bn) if bn else 0)))
            f.write(struct.pack('<II', len(js), 0x4E4F534A) + js)
            if bn: f.write(struct.pack('<II', len(bn), 0x004E4942) + bn)

FLIP = np.array([-1, 1, 1], np.float32)

# ---------- animation (Mecanim generic clips) ----------
def clip_curves(c):
    """Decode a Mecanim clip into per-curve evaluators: returns (n_curves, eval(i, times) -> values)."""
    cl = c.m_MuscleClip.m_Clip.data
    sc, dc, cc = cl.m_StreamedClip, cl.m_DenseClip, cl.m_ConstantClip
    ns = sc.curveCount; nd = dc.m_CurveCount; nc = len(cc.data)
    keys = {}
    raw = np.array(sc.data, np.uint32).tobytes(); p = 0; n = len(raw)
    fl = np.frombuffer(raw, '<f4'); u = np.frombuffer(raw, '<u4')
    w = 0; W = len(u)
    while w + 2 <= W:
        t = fl[w]; nk = int(u[w + 1]); w += 2
        for _ in range(nk):
            idx = int(u[w]); keys.setdefault(idx, []).append((t, fl[w + 1:w + 5])); w += 5
    ev = {}
    for i, ks in keys.items():
        ks = [k for k in ks if np.isfinite(k[0])]
        if not ks: continue
        T = np.array([k[0] for k in ks], np.float64); C = np.array([k[1] for k in ks], np.float64)
        ev[i] = (T, C)
    dense = np.array(dc.m_SampleArray, np.float32).reshape(-1, nd) if nd and dc.m_SampleArray else None
    const = np.array(cc.data, np.float32)
    def evaluate(i, times):
        if i < ns:
            if i not in ev: return np.zeros(len(times))
            T, C = ev[i]; k = np.clip(np.searchsorted(T, times, 'right') - 1, 0, len(T) - 1); dt = np.maximum(times - T[k], 0)
            a, b, c_, d = C[k, 0], C[k, 1], C[k, 2], C[k, 3]
            return ((a * dt + b) * dt + c_) * dt + d
        i -= ns
        if i < nd:
            f = (times - dc.m_BeginTime) * dc.m_SampleRate; f0 = np.clip(np.floor(f).astype(int), 0, len(dense) - 1); f1 = np.clip(f0 + 1, 0, len(dense) - 1)
            r = np.clip(f - f0, 0, 1); return dense[f0, i] * (1 - r) + dense[f1, i] * r
        i -= nd
        return np.full(len(times), const[i] if i < nc else 0.0)
    return ns + nd + nc, evaluate

def euler_to_quat(e):
    """Unity Euler degrees (applied Z, then X, then Y) -> quaternion xyzw, array (n,3) -> (n,4)."""
    x, y, z = np.radians(e[:, 0]) / 2, np.radians(e[:, 1]) / 2, np.radians(e[:, 2]) / 2
    cx, sx, cy, sy, cz, sz = np.cos(x), np.sin(x), np.cos(y), np.sin(y), np.cos(z), np.sin(z)
    return np.stack([cy * sx * cz + sy * cx * sz, sy * cx * cz - cy * sx * sz, cy * cx * sz - sy * sx * cz, cy * cx * cz + sy * sx * sz], 1)

def add_animations(g, clips, path_nodes, rest):
    """clips: AnimationClip objects; path_nodes: crc32(path) -> node index for several candidate roots; rest: node -> (t, r, s) in glTF space."""
    done = 0; skipped = []
    for c in clips:
        try:
            gb = c.m_ClipBindingConstant.genericBindings
            tb = [b for b in gb if b.typeID == 4]
            if not tb: continue
            best = max(path_nodes, key=lambda m: sum(b.path in m for b in tb))
            if sum(b.path in best for b in tb) < 0.6 * len(tb): skipped.append(c.m_Name); continue
            ncurves, evaluate = clip_curves(c)
            start, stop = float(c.m_MuscleClip.m_StartTime), float(c.m_MuscleClip.m_StopTime)
            rate = float(c.m_SampleRate or 30) or 30.0
            times = np.arange(start, stop + 1e-6, 1.0 / rate) if stop > start else np.array([start])
            if times[-1] < stop - 1e-4: times = np.append(times, stop)
            tin = None; samplers = []; channels = []; ci = 0
            for b in gb:
                dims = {1: 3, 2: 4, 3: 3, 4: 3}.get(b.attribute, 1) if b.typeID == 4 else 1
                if b.typeID == 4 and b.path in best and b.attribute in (1, 2, 3, 4):
                    v = np.stack([evaluate(ci + k, times) for k in range(dims)], 1)
                    node = best[b.path]
                    if b.attribute == 1: path, v = 'translation', v * FLIP
                    elif b.attribute == 3: path = 'scale'
                    else:
                        if b.attribute == 4: v = euler_to_quat(v)
                        v = v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)
                        v = v * np.array([1, -1, -1, 1]); path = 'rotation'
                        for k in range(1, len(v)):
                            if np.dot(v[k], v[k - 1]) < 0: v[k] = -v[k]
                    v = v.astype(np.float32)
                    r0 = {'translation': 0, 'rotation': 1, 'scale': 2}[path]
                    still = np.abs(v - v[0]).max() < 1e-5
                    if still and np.abs(v[0] - np.array(rest[node][r0], np.float32)).max() < 1e-4 * (1 if path != 'rotation' else 1): pass  # same as rest pose: leave out
                    else:
                        if tin is None: tin = g.acc((times - start).astype(np.float32), 'SCALAR', 5126, minmax=True)
                        vv = v[:1] if still else v
                        ti = tin if not still else g.acc(np.zeros(1, np.float32), 'SCALAR', 5126, minmax=True)
                        samplers.append({'input': ti, 'output': g.acc(vv, 'VEC4' if path == 'rotation' else 'VEC3', 5126), 'interpolation': 'LINEAR'})
                        channels.append({'sampler': len(samplers) - 1, 'target': {'node': node, 'path': path}})
                ci += dims
            if channels:
                g.j.setdefault('animations', []).append({'name': c.m_Name, 'samplers': samplers, 'channels': channels}); done += 1
        except Exception as e:
            skipped.append(f'{c.m_Name}: {e!r}')
    return done, skipped
MOUTH_TILE = (int(os.environ.get('MOUTH_ROW', 4)), int(os.environ.get('MOUTH_COL', 0)))  # default mouth from the 8x8 sheet

def mouth_rect(tri, V, U):
    """The eye/mouth submesh is a few separate patches; the lowest one is the mouth. Return its UV box (Unity UV, v up)."""
    T = np.array(tri).reshape(-1, 3); par = {}
    def f(x):
        while par.get(x, x) != x: x = par[x]
        return x
    for a, b, c in T:
        ra, rb, rc = f(a), f(b), f(c); par[rb] = ra; par[rc] = ra
    groups = {}
    for v in np.unique(T): groups.setdefault(f(v), []).append(v)
    if len(groups) < 2: return None
    low = min(groups.values(), key=lambda g: V[g, 1].mean())
    u = U[low]; return (float(u[:, 0].min()), float(u[:, 1].min()), float(u[:, 0].max()), float(u[:, 1].max()))

def mouth_tris(tri, V):
    """Boolean mask over the triangles: True for the mouth patch (the lowest separate patch of the eye/mouth submesh)."""
    T = np.array(tri).reshape(-1, 3); par = {}
    def f(x):
        while par.get(x, x) != x: x = par[x]
        return x
    for a, b, c in T:
        ra, rb, rc = f(a), f(b), f(c); par[rb] = ra; par[rc] = ra
    roots = np.array([f(a) for a in T[:, 0]]); groups = {r: np.unique(T[roots == r]) for r in set(roots)}
    if len(groups) < 2: return None
    low = min(groups, key=lambda r: V[groups[r], 1].mean())
    return roots == low

def tile_of(v):
    """SetMouthTile value row*100+col, rows counted from the bottom of the 8x8 sheet -> (image row, col)."""
    return (7 - v // 100, v % 100)

def bake_mouth(im, mouth_tex, rect, tile=None):
    """The game draws the mouth from a shared 8x8 sheet onto the mouth patch at run time; bake one mouth into that patch's UV box."""
    from PIL import Image
    a = np.asarray(im.convert('RGBA')).copy(); H, W = a.shape[:2]
    x0, x1 = int(round(rect[0] * W)), int(round(rect[2] * W)); y0, y1 = int(round((1 - rect[3]) * H)), int(round((1 - rect[1]) * H))
    x0, y0 = max(0, x0), max(0, y0); x1, y1 = min(W, max(x1, x0 + 1)), min(H, max(y1, y0 + 1))
    sheet = mouth_tex.image.convert('RGBA'); tw, th = sheet.width // 8, sheet.height // 8
    r, col = tile or MOUTH_TILE; tile = sheet.crop((col * tw, r * th, col * tw + tw, r * th + th))
    tile = tile.resize((x1 - x0, y1 - y0), Image.LANCZOS)  # the tile fills the patch, as the shader maps it
    a[y0:y1, x0:x1] = np.asarray(tile)
    return Image.fromarray(a, 'RGBA')

MOUTH_DEFAULT = 300  # small smile; the most common resting mouth in the clips' SetMouthTile events

def add_mouths(g, pending, clips, material, root_idx, info):
    """Mouth shapes: one copy of the mouth patch per shape the clips use, each with a 'hide' shape key.
    The clips' SetMouthTile events become step keys on those shape keys, so the mouth changes as in the game."""
    events = {}
    for c in clips:
        ev = [(float(e.time) - float(c.m_MuscleClip.m_StartTime), int(e.intParameter)) for e in c.m_Events if e.functionName == 'SetMouthTile']
        ev = [(max(0.0, t), v) for t, v in ev if 0 <= v // 100 < 8 and 0 <= v % 100 < 8]
        if ev: events[c.m_Name] = sorted(ev)
    vals = sorted({MOUTH_DEFAULT} | {v for ev in events.values() for _, v in ev})
    nodes = {}  # value -> list of node indices (one per pending patch)
    for pm in pending:
        T = pm['tris']; idx = np.unique(T); V = pm['V']
        D = np.zeros_like(V); D[idx] = V[idx].mean(0) - V[idx]  # collapse the patch to its centre
        dacc = g.acc(D, 'VEC3', 5126, 34962, minmax=True)
        iacc = g.acc(T[:, [0, 2, 1]].reshape(-1), 'SCALAR', 5125, 34963)
        for v in vals:
            prim = {'attributes': pm['attrs'], 'indices': iacc, 'mode': 4, 'targets': [{'POSITION': dacc}]}
            mi = material(pm['mt'], pm['rect'], tile_of(v))
            if mi is not None: prim['material'] = mi
            g.j['meshes'].append({'name': f'{pm["name"]}_Mouth_{v:03d}', 'primitives': [prim], 'weights': [0.0 if v == MOUTH_DEFAULT else 1.0], 'extras': {'targetNames': ['hide']}})
            nd = {'name': f'Mouth_{v:03d}', 'mesh': len(g.j['meshes']) - 1}
            if pm['skin'] is not None: nd['skin'] = pm['skin']
            g.j['nodes'].append(nd); g.j['nodes'][root_idx].setdefault('children', []).append(len(g.j['nodes']) - 1)
            nodes.setdefault(v, []).append(len(g.j['nodes']) - 1)
    anims = {a['name']: a for a in g.j.get('animations', [])}
    for cname, ev in events.items():
        a = anims.get(cname)
        if a is None: a = {'name': cname, 'samplers': [], 'channels': []}; g.j.setdefault('animations', []).append(a); anims[cname] = a
        times = sorted({0.0} | {t for t, _ in ev}); cur = []; state = MOUTH_DEFAULT; k = 0
        for t in times:
            while k < len(ev) and ev[k][0] <= t: state = ev[k][1]; k += 1
            cur.append(state)
        tin = g.acc(np.array(times, np.float32), 'SCALAR', 5126, minmax=True)
        for v, ns in nodes.items():
            out = g.acc(np.array([[0.0 if s == v else 1.0] for s in cur], np.float32).reshape(-1), 'SCALAR', 5126)
            a['samplers'].append({'input': tin, 'output': out, 'interpolation': 'STEP'}); si = len(a['samplers']) - 1
            for nd in ns: a['channels'].append({'sampler': si, 'target': {'node': nd, 'path': 'weights'}})
    info['mouth_shapes'] = len(vals); info['mouth_clips'] = len(events)

def export(root_go, out_path, comps, clips=None, roots=None, name='scene'):
    """root_go: a prefab's root GameObject; or roots: the root Transforms of a scene (then a node named `name` holds them)."""
    USED.clear(); [use(c) for c in clips or ()]; g = GLB(); node_of = {}; info = dict(meshes=0, skinned=0, morphs=0, tris=0, skipped_inactive=0, textures=0, missing_tex=0)
    texcache = {}; matcache = {}; mcache = {}; mouth_pending = []
    scene = roots is not None or bool(os.environ.get('SCENE_RULES'))  # stage/prop rules: cut-out only for cut-out materials, vertex colours on
    def add_node(tf, parent_active):
        go = rd(tf.m_GameObject); idx = len(g.j['nodes'])
        p, q, sc = tf.m_LocalPosition, tf.m_LocalRotation, tf.m_LocalScale
        n = {'name': go.m_Name if go else 'node'}
        if (p.x, p.y, p.z) != (0, 0, 0): n['translation'] = [-p.x, p.y, p.z]
        if (q.x, q.y, q.z, q.w) != (0, 0, 0, 1): n['rotation'] = [q.x, -q.y, -q.z, q.w]
        if (sc.x, sc.y, sc.z) != (1, 1, 1): n['scale'] = [sc.x, sc.y, sc.z]
        g.j['nodes'].append(n); node_of[key(tf)] = idx
        active = parent_active and bool(go and go.m_IsActive)
        kids = []
        for c in tf.m_Children:
            ct = rd(c)
            if ct is not None: kids.append(add_node(ct, active))
        if kids: n['children'] = kids
        if go is not None: n['_go'] = key(go); n['_active'] = active
        return idx
    if roots is not None:
        g.j['nodes'].append({'name': name}); kids = [add_node(t, True) for t in roots]
        if kids: g.j['nodes'][0]['children'] = kids
        g.j['scenes'][0]['nodes'] = [0]
    else:
        root_tf = None
        for c in root_go.m_Component:
            o = rd(getattr(c, 'component', c))
            if o is not None and o.object_reader.type.name in ('Transform', 'RectTransform'): root_tf = o; break
        g.j['scenes'][0]['nodes'] = [add_node(root_tf, True)]
    root_idx = g.j['scenes'][0]['nodes'][0]

    def material(mat, rect=None, tile=None):
        if mat is None: return None
        k = key(mat) + ((rect, tile) if rect else ())
        if k in matcache: return matcache[k]
        m = {'name': mat.m_Name, 'pbrMetallicRoughness': {'metallicFactor': 0.0, 'roughnessFactor': 1.0}, 'extensions': {'KHR_materials_unlit': {}}}
        tex = None; envs = {nm(a): b for a, b in mat.m_SavedProperties.m_TexEnvs}
        for name in ('_MainTex', '_BaseMap', '_BaseColorMap', '_MainTexture'):
            if name in envs and (t := rd(envs[name].m_Texture)) is not None: tex = t; break
        if tex is None:
            for a, b in envs.items():
                if (t := rd(b.m_Texture)) is not None and not re.search(r'normal|bump|mask|ramp|shadow|matcap|noise|data|flow|distort|ripple|spec|reflect|emi|light|lut|dissolve|cube', a, re.I): tex = t; break
        cols = {nm(a): b for a, b in mat.m_SavedProperties.m_Colors}
        if scene and tex is not None and (re.search(r'mask|noise|fog|flow(?!er)|caustic|ripple|(?<!micro)wave|normal', tex.m_Name, re.I) or re.search(r'_RGB', mat.m_Name)): tex = None  # data, not colour
        if scene and tex is None:  # e.g. water: painted with its surface colour
            for cn in ('_SurfaceColor', '_WaterColor', '_ShallowColor', '_MainColor', '_BaseColor', '_Color'):
                if cn in cols and not (cols[cn].r == cols[cn].g == cols[cn].b == 1):
                    c = cols[cn]; m['pbrMetallicRoughness']['baseColorFactor'] = [min(1, max(0, c.r)), min(1, max(0, c.g)), min(1, max(0, c.b)), 1.0]; break
        mouth = rd(envs['_MouthTileTex'].m_Texture) if '_MouthTileTex' in envs else None
        if tex is None and '_Tint' in cols:  # untextured parts (eyebrows) are painted with the tint
            c = cols['_Tint']; m['pbrMetallicRoughness']['baseColorFactor'] = [min(1, max(0, c.r)), min(1, max(0, c.g)), min(1, max(0, c.b)), 1.0]
        if tex is not None and tex.object_reader.type.name == 'Texture2D':
            bake = mouth is not None and rect is not None
            tk = key(tex) + ((rect, tile) if bake else ())
            if tk not in texcache:
                try:
                    im = tex.image
                    if bake: im = bake_mouth(im, mouth, rect, tile); info['mouth_baked'] = info.get('mouth_baked', 0) + 1
                    buf = io.BytesIO(); im.save(buf, 'PNG')
                    a = np.asarray(im.convert('RGBA'))[..., 3]
                    g.j['images'].append({'name': tex.m_Name, 'mimeType': 'image/png', 'bufferView': g.view(buf.getvalue())})
                    g.j['textures'].append({'sampler': 0, 'source': len(g.j['images']) - 1})
                    low = float((a < 128).mean())  # alpha that is low almost everywhere holds other data (a mask), not cut-outs
                    texcache[tk] = (len(g.j['textures']) - 1, bool((a < 250).mean() > 0.001) and low < 0.9); info['textures'] += 1
                except Exception: texcache[tk] = None
            if texcache[tk]:
                ti, alpha = texcache[tk]; m['pbrMetallicRoughness']['baseColorTexture'] = {'index': ti}
                if scene:
                    fl = {nm(a): b for a, b in mat.m_SavedProperties.m_Floats}
                    alpha = alpha and (mat.m_CustomRenderQueue >= 2450 or fl.get('_AlphaClip', 0) >= 1 or fl.get('_Surface', 0) >= 1
                                       or bool(re.search(r'cutout|alpha|trans|leaf|leaves|grass|fence|tree|plant|cloud|fx', mat.m_Name, re.I)))
                if alpha: m['alphaMode'] = 'MASK'; m['alphaCutoff'] = 0.5
        else: info['missing_tex'] += 1
        g.j['materials'].append(m); matcache[k] = len(g.j['materials']) - 1; return matcache[k]

    for n in list(g.j['nodes']):
        gk = n.pop('_go', None); active = n.pop('_active', False)
        if gk is None or gk not in comps: continue
        c = comps[gk]; r = c.get('smr') or c.get('mr')
        if r is None: continue
        mesh = rd(r.m_Mesh) if 'smr' in c else (rd(c['mf'].m_Mesh) if 'mf' in c else None)
        if mesh is None: continue
        if not active or not getattr(r, 'm_Enabled', True): info['skipped_inactive'] += 1; continue
        sbi = getattr(r, 'm_StaticBatchInfo', None) if 'smr' not in c else None
        subs = range(sbi.firstSubMesh, sbi.firstSubMesh + sbi.subMeshCount) if sbi is not None and sbi.subMeshCount else None
        mk = key(mesh)
        if mk in mcache and 'smr' not in c:
            h, V, attrs, alltris = mcache[mk]
        else:
            h = MeshHandler(mesh); h.process()
            if not h.m_Vertices: continue
            V = np.array(h.m_Vertices, np.float32)[:, :3] * FLIP
            attrs = {'POSITION': g.acc(V, 'VEC3', 5126, 34962, minmax=True)}
            if h.m_Normals and len(h.m_Normals) == len(V):
                N = np.array(h.m_Normals, np.float32)[:, :3] * FLIP; ln = np.linalg.norm(N, axis=1, keepdims=True); ln[ln == 0] = 1
                attrs['NORMAL'] = g.acc(N / ln, 'VEC3', 5126, 34962)
            if h.m_UV0 and len(h.m_UV0) == len(V):
                U = np.array(h.m_UV0, np.float32)[:, :2].copy(); U[:, 1] = 1 - U[:, 1]; attrs['TEXCOORD_0'] = g.acc(U, 'VEC2', 5126, 34962)
            if scene and h.m_Colors and len(h.m_Colors) == len(V):
                C = np.clip(np.array(h.m_Colors, np.float32).reshape(len(V), -1)[:, :4], 0, 1)
                if C.shape[1] == 3: C = np.c_[C, np.ones(len(C), np.float32)]
                C[:, 3] = 1  # alpha is often data
                if np.abs(C[:, :3] - 1).max() > 1e-3: attrs['COLOR_0'] = g.acc(C, 'VEC4', 5126, 34962)
            alltris = h.get_triangles()
            if 'smr' not in c: mcache[mk] = (h, V, attrs, alltris); attrs = dict(attrs)
        if subs is not None:  # static batching: this renderer is a few submeshes of a combined mesh already in world space
            n = {'name': n['name'] + ' (static)'}; g.j['nodes'].append(n); g.j['nodes'][root_idx].setdefault('children', []).append(len(g.j['nodes']) - 1)
        skin = None
        if 'smr' in c and h.m_BoneWeights and r.m_Bones and mesh.m_BindPose:
            bones = [node_of.get(key(b)) if (b := rd(pp)) is not None else None for pp in r.m_Bones]
            if all(b is not None for b in bones):
                J = np.array(h.m_BoneIndices, np.int64).reshape(len(V), -1)[:, :4]; W = np.array(h.m_BoneWeights, np.float32).reshape(len(V), -1)[:, :4]
                if J.shape[1] < 4: J = np.pad(J, ((0, 0), (0, 4 - J.shape[1])))
                if W.shape[1] < 4: W = np.pad(W, ((0, 0), (0, 4 - W.shape[1])))
                J = np.clip(J, 0, len(bones) - 1).astype(np.uint16)
                # UnityPy decodes the 4th weight of compressed meshes wrong (gives e.g. -27 instead of 3/31): it is 1 minus the other three
                neg = (W < 0).any(1)
                if neg.any(): W[neg, 3] = np.clip(1 - W[neg, :3].sum(1), 0, 1); info['weights_fixed'] = info.get('weights_fixed', 0) + int(neg.sum())
                s = W.sum(1, keepdims=True); bad = s[:, 0] <= 0; W[bad] = [1, 0, 0, 0]; J[bad] = 0; W = W / np.maximum(W.sum(1, keepdims=True), 1e-8)
                J[W == 0] = 0
                attrs['JOINTS_0'] = g.acc(J, 'VEC4', 5123, 34962); attrs['WEIGHTS_0'] = g.acc(W, 'VEC4', 5126, 34962)
                S = np.diag([-1, 1, 1, 1]).astype(np.float32)
                ibm = np.stack([S @ np.array([[getattr(bp, f'e{r_}{c_}') for c_ in range(4)] for r_ in range(4)], np.float32) @ S for bp in mesh.m_BindPose])
                ibm = ibm.transpose(0, 2, 1).reshape(-1, 16)  # column-major
                g.j['skins'].append({'joints': bones, 'inverseBindMatrices': g.acc(ibm, 'MAT4', 5126)}); skin = len(g.j['skins']) - 1; info['skinned'] += 1
        targets = []; tnames = []; weights = []
        shapes = getattr(mesh, 'm_Shapes', None)
        if shapes is not None and shapes.channels:
            bw = list(getattr(r, 'm_BlendShapeWeights', None) or [])
            for ci, ch in enumerate(shapes.channels):
                sh = shapes.shapes[ch.frameIndex + ch.frameCount - 1]; D = np.zeros_like(V)
                for bv in shapes.vertices[sh.firstVertex: sh.firstVertex + sh.vertexCount]:
                    if bv.index < len(D): D[bv.index] = (-bv.vertex.x, bv.vertex.y, bv.vertex.z)
                targets.append({'POSITION': g.acc(D, 'VEC3', 5126, 34962, minmax=True)}); tnames.append(ch.name)
                weights.append(min(1.0, (bw[ci] if ci < len(bw) else 0) / 100.0))
            info['morphs'] += len(targets)
        prims = []; mats = list(r.m_Materials)
        sel = [(i - subs.start, alltris[i]) for i in subs if i < len(alltris)] if subs is not None else list(enumerate(alltris))
        for si, tri in sel:
            if not tri: continue
            I = np.array(tri, np.uint32)[:, [0, 2, 1]].reshape(-1)  # winding flips with the mirrored X
            info['tris'] += len(tri)
            p = {'attributes': attrs, 'indices': g.acc(I, 'SCALAR', 5125, 34963), 'mode': 4}
            mt = rd(mats[min(si, len(mats) - 1)]) if mats else None; rect = None
            if scene and mt is not None and re.search(r'collision|_fog|fog_', mt.m_Name, re.I): continue  # invisible helper meshes and fog layers
            if scene and mt is not None and re.fullmatch(r'\d+ - Default', mt.m_Name) and not any(b.m_Texture.m_PathID for _, b in mt.m_SavedProperties.m_TexEnvs): continue  # untextured effect placeholders
            if scene and mt is None and mats: continue  # material in a bundle that is not shipped: an effect or helper
            if scene and mt is not None and (re.search(r'_(cover|hole)$', mt.m_Name, re.I)): continue  # stencil masks that cut window holes
            if mt is not None and h.m_UV0 and any(nm(a_) == '_MouthTileTex' for a_, _ in mt.m_SavedProperties.m_TexEnvs):
                Vr = np.array(h.m_Vertices, np.float32)[:, :3]
                rect = mouth_rect(tri, Vr, np.array(h.m_UV0, np.float32)[:, :2])
                mask = mouth_tris(tri, Vr) if clips and rect else None
                if mask is not None and mask.any() and (~mask).any():  # mouth patch goes to switchable copies, one per mouth shape
                    T = np.array(tri, np.uint32).reshape(-1, 3)
                    mouth_pending.append(dict(tris=T[mask], mt=mt, rect=rect, attrs=attrs, skin=skin, V=V, name=mesh.m_Name))
                    p['indices'] = g.acc(T[~mask][:, [0, 2, 1]].reshape(-1), 'SCALAR', 5125, 34963); rect = None
            mi = material(mt, rect) if mt is not None else None
            if mi is not None: p['material'] = mi
            if targets: p['targets'] = targets
            prims.append(p)
        if not prims: continue
        me = {'name': mesh.m_Name, 'primitives': prims}
        if targets: me['weights'] = weights; me['extras'] = {'targetNames': tnames}
        g.j['meshes'].append(me); n['mesh'] = len(g.j['meshes']) - 1; info['meshes'] += 1
        if skin is not None: n['skin'] = skin
    if clips and info['meshes']:
        import zlib
        rest = {i: (n.get('translation', [0, 0, 0]), n.get('rotation', [0, 0, 0, 1]), n.get('scale', [1, 1, 1])) for i, n in enumerate(g.j['nodes'])}
        maps = []
        def paths(i, pre, m):
            for ch in g.j['nodes'][i].get('children', []):
                p = (pre + '/' if pre else '') + g.j['nodes'][ch]['name']; m[zlib.crc32(p.encode('utf-8'))] = ch; paths(ch, p, m)
        root = g.j['scenes'][0]['nodes'][0]
        for r_ in [root] + g.j['nodes'][root].get('children', []):
            m = {zlib.crc32(b''): r_}; paths(r_, '', m); maps.append(m)
        info['animations'], sk = add_animations(g, clips, maps, rest)
        if sk: info['anim_skipped'] = len(sk); info['anim_skipped_names'] = sk[:5]
    if mouth_pending:
        add_mouths(g, mouth_pending, clips or [], material, root_idx, info)
    if info['meshes']: g.save(out_path)
    return info

B = os.environ.get('BA_B', '')
SKIP = re.compile(r'shader|render-pipelines|effect|audio|timeline|animationclip', re.I)
def with_deps(files, idx, depth=4, skip=SKIP):
    """Add the bundles that the given bundles reference (by CAB name), a few levels deep, leaving out shaders/effects/audio."""
    SKIP = skip
    have = {os.path.basename(f) for f in files}; files = list(files); todo = list(files)
    for _ in range(depth):
        nxt = []
        for f in todo:
            try: env = UnityPy.load(f)
            except Exception: continue
            for sf in env.files.values():
                for sub in getattr(sf, 'files', {}).values():
                    for ext in getattr(sub, 'externals', []) or []:
                        cab = os.path.basename(ext.path).lower().split('.')[0]; b = idx.get(cab)
                        if b and b not in have and not SKIP.search(b): have.add(b); nxt.append(os.path.join(B, b))
        files += nxt; todo = nxt
        if not nxt: break
    return files
