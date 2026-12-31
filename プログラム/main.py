"""ブルアカの更新で増えた素材と、中身が変わった素材を取り出して、日本語の名前で BlueArchive_素材 に入れる。
ふだんは「ブルアカ素材抽出.exe」から動く。
  main.py              全部取り出す（中身が変わったものは、昔のファイルに上書きする）
  main.py --pick FILE  FILE に書いたもの（種類<TAB>番号）だけを取り出す
  main.py --list FILE  何が増えて何が変わったかを FILE に書くだけ
選ばなかったものは記録しないので、次もまた一覧に出る。記録がないとき（はじめてのとき）は、いま入っているものが全部「増えた」になる。"""
import os, re, sys, csv, json, time, glob, shutil, zlib, struct, collections, datetime, subprocess, argparse, traceback, urllib.request, ssl, ctypes
from multiprocessing import Pool
HERE = os.path.dirname(os.path.abspath(__file__)); TOOL = os.path.dirname(HERE); sys.path.insert(0, HERE)
JP = re.compile(r'[ぁ-んァ-ヶ一-龥]'); BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
KINDS = {'背景': lambda p: p.split('/03_Scenario/01_Background/', 1)[1] if '/03_Scenario/01_Background/' in p else None,
         'ミニスチル': lambda p: p.split('/03_Scenario/04_ScenarioImage/', 1)[1] if '/03_Scenario/04_ScenarioImage/' in p else None,
         '音楽': lambda p: p.split('/Audio/BGM/', 1)[1] if '/Audio/BGM/' in p else None,
         'ボイス': lambda p: p.split('/VOC_JP/', 1)[1] if (p.startswith('Prologue/Audio/VOC_JP/') and p.lower().endswith('.ogg')) or (p.startswith('GameData/Audio/VOC_JP/') and p.lower().endswith('.zip')) else None}      # zip: キャラクターごとにまとめて、暗号をかけてあるボイス

ORDER = ['立ち絵', 'メモロビ', '背景', 'ミニスチル', '音楽', '効果音', 'ボイス', '3Dモデル', 'ステージ', 'カフェ家具', '障害物']
MB = {'立ち絵': 33, 'メモロビ': 9, '効果音': 1.9, '3Dモデル': 5.5, 'ステージ': 14, 'カフェ家具': 0.4, '障害物': 0.3}      # 1 件のだいたいの大きさ（MB）
LONGEST = 145                                               # 素材のフォルダの中でいちばん長いパス。Windows は全部で 259 文字まで

def nproc(n, most, gb):
    """同時に動かす数: 仕事の数、CPU の数、空いているメモリに合わせる"""
    class M(ctypes.Structure): _fields_ = [('n', ctypes.c_ulong), ('load', ctypes.c_ulong)] + [(x, ctypes.c_ulonglong) for x in ('total', 'free', 'pt', 'pf', 'vt', 'vf', 'x')]
    m = M(); m.n = ctypes.sizeof(m); ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return max(1, min(n, most, os.cpu_count() or 1, int(m.free / 2**30 / gb)))
def tick(kind, mb): print(f'\t{kind}\t{mb:.2f}', flush=True)      # 画面の進みぐあい用

class T:                                                    # 1 回の取り出し
    def __init__(s, a):
        p = os.path.join(TOOL, '設定.json'); cfg = json.load(open(p, encoding='utf-8-sig')) if os.path.exists(p) else {}; s.a = a
        s.game = a.game or cfg.get('ゲームのフォルダ') or ''; s.root = os.path.abspath(a.root or cfg.get('素材のフォルダ') or os.path.join(TOOL, 'BlueArchive_素材')); s.data = os.path.abspath(a.data or cfg.get('制作データのフォルダ') or '') if (a.data or cfg.get('制作データのフォルダ')) else ''
        s.B = os.path.join(s.game, r'BlueArchive_Data\StreamingAssets\AssetBundles'); s.R = os.path.join(s.game, r'BlueArchive_Data\StreamingAssets\MediaPatch')
        s.keep = os.path.abspath(a.state or os.path.join(TOOL, '記録')); os.makedirs(s.keep, exist_ok=True); s.sp = os.path.join(s.keep, '取り出し済み.json')
        s.work = os.path.join(s.keep, '_作業中'); s.new = collections.defaultdict(list); s.up = collections.defaultdict(list); s.note = []; s.bad = []
        s.first = not os.path.exists(s.sp); s.net = {}; s.memo = {}
        s.st = {'media': {}, 'spine': {}, 'chara': {}, 'scene': {}, 'sfx': [], 'prop': []} if s.first else json.load(open(s.sp, encoding='utf-8')); s.st.setdefault('deps', {}); s.st.setdefault('lobby', {})      # deps: 3D の物 → 取り出しに使ったバンドル
    def save(s):
        json.dump(s.st, open(s.sp + '.tmp', 'w', encoding='utf-8'), ensure_ascii=False); os.replace(s.sp + '.tmp', s.sp)
    # ---- 一覧（CSV）
    def rows(s, p): return list(csv.reader(open(p, encoding='utf-8-sig', newline=''))) if os.path.exists(p) else []
    def add_rows(s, p, head, new, key=0):
        """一覧に行を足す。同じ名前の行は新しいものに替える"""
        if not new: return
        old = s.rows(p); h = old[0] if old else head; k = lambda r: tuple(str(x).lower() for x in r[:key + 1]); new = {k(r): [str(x) for x in r] + [''] * (len(h) - len(r)) for r in new}
        body = sorted([r for r in old[1:] if k(r) not in new] + list(new.values()), key=k)
        with open(p + '.tmp', 'w', encoding='utf-8-sig', newline='') as f: w = csv.writer(f); w.writerow(h); w.writerows(body)
        os.replace(p + '.tmp', p)
    def put(s, src, q, same=None):
        """src を q に入れる。前のものと違えば上書き → '新' '変' '同' / 入れられなければ None"""
        try:
            old = os.path.exists(q)
            if old and (same or same_file)(src, q): return '同'
            os.makedirs(os.path.dirname(q), exist_ok=True); shutil.copyfile(src, q + '.tmp'); os.replace(q + '.tmp', q); return '変' if old else '新'      # 途中で止まっても、前のファイルがこわれない
        except OSError as e:
            s.bad.append(f'{os.path.relpath(q, s.root)}: 書きこめませんでした（ほかのソフトで開いていませんか？） {e.strerror}')
            try: os.remove(q + '.tmp')
            except OSError: pass
    def log(s, kind, name, r): {'新': s.new, '変': s.up}[r][kind].append(name) if r in ('新', '変') else None
    # ---- 公開データ（名前の表）。とれないときは前にとったものを使う
    def fetch(s, name, url):
        p = os.path.join(s.keep, name)
        if name in s.net: return s.net[name]
        b = None
        try:
            b = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=40, context=tls()).read()
            if name.endswith('.json'): json.loads(b)
            open(p, 'wb').write(b)
        except Exception as e:
            b = open(p, 'rb').read() if os.path.exists(p) else None; print(f'  （{name} を新しくできませんでした。' + ('前のものを使います）' if b else '名前が付かないものが出ます）'))
        s.net[name] = b; return b
    def students(s):
        if 'students' in s.memo: return s.memo['students']
        b = s.fetch('生徒の名前.json', 'https://schaledb.com/data/jp/students.min.json'); d = json.loads(b) if b else []
        s.memo['students'] = list(d.values()) if isinstance(d, dict) else d; return s.memo['students']
    def full(s, x): n, f = x['Name'], x.get('FamilyName') or ''; return BAD.sub('_', (n if f and n.startswith(f) else f + n).strip())
    def npcs(s):
        if 'npcs' in s.memo: return s.memo['npcs']
        by = collections.defaultdict(collections.Counter)
        for t in ('Excel', 'DB'):
            b = s.fetch(f'登場人物の名前_{t}.json', f'https://raw.githubusercontent.com/electricgoat/ba-data/jp/{t}/ScenarioCharacterNameExcelTable.json')
            for e in (json.loads(b)['DataList'] if b else []):
                k = (e.get('SpinePrefabName') or '').split('/')[-1].lower().replace('characterspine_', ''); n = (e.get('NameJP') or '').strip()
                if k and n and not re.fullmatch(r'[？?…・\s]+', n): by[k][n] += 1
        s.memo['npcs'] = by; return by
    def hand(s):
        """名前の手直し.txt: 元の名前=キャラクター,衣装"""
        if not hasattr(s, '_h'):
            p = os.path.join(TOOL, '名前の手直し.txt'); s._h = {}
            for l in (open(p, encoding='utf-8-sig').read().splitlines() if os.path.exists(p) else []):
                m = re.match(r'([A-Za-z0-9_]+)\s*[=＝]\s*(.+?)\s*[,、，]\s*(.+?)\s*$', l)
                if m: s._h[m[1].lower()] = (BAD.sub('_', m[2]), BAD.sub('_', m[3]))
        return s._h
    def table(s):
        """names.csv: 前もって調べてある立ち絵の名前 {元の名前: (キャラクター, 衣装)}"""
        if 'table' not in s.memo: s.memo['table'] = {r[0].lower(): (r[1], r[2]) for r in s.rows(os.path.join(HERE, 'names.csv'))[1:] if len(r) == 3}
        return s.memo['table']
    def bundles(s):
        if not hasattr(s, '_b'): s._b = sorted(n for n in os.listdir(s.B) if n.endswith('.bundle'))
        return s._b

    # ---- いまのゲームに何が入っているか
    def scan(s):
        import jobs
        cur = {k: {} for k in ('media', 'spine', 'lobby', 'chara', 'scene')}; s.miss = 0
        disk = collections.defaultdict(list)
        for e in os.scandir(s.R):
            if e.is_file() and '_' in e.name: disk[int(e.name.split('_')[1])].append((e.path, e.stat().st_size))
        s.mfile = {}
        for path, size, crc in jobs.media_catalog(s.R):
            for kind, f in KINDS.items():
                rel = f(path)
                if not rel: continue
                k = f'{kind}/{rel}'.lower()
                if k in cur['media']: break
                hit = [f for f, n in disk.get(crc, []) if n == size]
                if not hit: s.miss += 1; break
                assert '..' not in rel and ':' not in rel
                cur['media'][k] = crc; s.mfile[k] = (kind, rel, hit[0]); break
        g = collections.defaultdict(list); lob = collections.defaultdict(list)
        for n in s.bundles():
            m = re.match(r'assets-_mx-spinelobbies-(.+?)-_mxdependency-(textassets|textures)-', n)
            if m: lob[m[1]].append(n); continue
            m = re.match(r'assets-_mx-spinecharacters-(.+?)-_mxdependency-(textassets|textures)-', n)
            if m: g[m[1]].append(n); continue
            m = re.match(r'prologdepengroup-assets-_mx-spinecharacters-(.+?)-_mxprolog-', n)                     # チュートリアルに出る子（アロナ、ユウカなど）は 1 つにまとまっている
            if m: g[m[1]].append(n); continue
            m = re.match(r'character-(.+?)-_mxload-(prefabs|animatorcontrollers|animationclips)', n)
            if m: cur['chara'].setdefault(m[1], []).append(n); continue
            if 'scenes_all' in n: cur['scene'].setdefault(re.sub(r'_mxload-scenes.*', '', n).rstrip('_-'), []).append(n)
        cur['spine'] = {k: v for k, v in g.items() if any('-_mxprolog-' in x for x in v) or (any('-textassets-' in x for x in v) and any('-textures-' in x for x in v))}
        cur['lobby'] = {k: v for k, v in lob.items() if not k.startswith('_mxcommon') and any('-textassets-' in x for x in v) and any('-textures-' in x for x in v)}
        cur['chara'] = {k: v for k, v in cur['chara'].items() if any('-_mxload-prefabs' in x for x in v)}
        cur['sfx'] = [n for n in s.bundles() if re.match(r'(audio-sfx|prologgroup-assets|minigame-rhythm-soundeffect)', n) or (n.startswith('assets') and re.search(r'audio|sfx|sound', n))]
        cur['prop'] = [n for n in s.bundles() if n.startswith(('cafe-_mxload-prefabs', 'obstacle-new-_mxload-prefabs'))]
        s.cur = cur
    def diff(s, kind):
        """→ (新しい, 中身が変わった)"""
        c, o = s.cur[kind], s.st[kind]
        return sorted(k for k in c if k not in o), sorted(k for k in c if k in o and (o[k] != c[k] or s.stale(k)))
    def stale(s, k):
        """3D の物で使ったテクスチャや形だけが変わったか（バンドルは、中身が変わると名前も変わる）"""
        if 'have' not in s.memo: s.memo['have'] = set(s.bundles())
        return any(b not in s.memo['have'] for b in s.st['deps'].get(k, ()))
    def used(s, k, res): s.st['deps'][k] = sorted({b for r in res for b in r.get('used', ())})
    def cab(s):
        """部品の名前 → バンドル の表。増えたバンドルだけ読む"""
        import jobs
        from concurrent.futures import ThreadPoolExecutor
        p = os.path.join(s.keep, 'バンドルの部品.json'); old = json.load(open(p, encoding='utf-8')) if os.path.exists(p) else {}
        have = set(s.bundles()); d = {k: v for k, v in old.items() if k in have}; need = [n for n in have if n not in d]
        def one(n):
            try: return n, jobs.cab_names(os.path.join(s.B, n))
            except Exception: return n, None
        if need:
            with ThreadPoolExecutor(16) as ex: d.update((n, v) for n, v in ex.map(one, need) if v is not None)
            json.dump(d, open(p, 'w', encoding='utf-8'))
        idx = {}
        for n in sorted(d):
            for x in d[n]: idx.setdefault(x, n)
        q = os.path.join(s.work, 'cab.json'); json.dump(idx, open(q, 'w', encoding='utf-8')); os.environ['BA_CAB'] = q

    # ---- 背景・ミニスチル・音楽・ボイス
    def media(s, keys):
        import jobs
        titles = None; rows = collections.defaultdict(list); have = {r[4].lower(): r for r in s.rows(os.path.join(s.root, '音楽一覧.csv'))[1:]}; packs = [k for k in keys if s.mfile[k][0] == 'ボイス' and k.endswith('.zip')]
        try:
            for k in keys:
                if k in packs: continue
                kind, rel, src = s.mfile[k]; d = open(src, 'rb').read()
                if zlib.crc32(d) != s.cur['media'][k]: s.bad.append(f'{kind} {rel}: ファイルが壊れています'); continue
                name = rel.replace('/', '\\'); title = art = why = ''
                if kind == '音楽':
                    m = re.match(r'Theme_(\d+)(_.+)?\.ogg$', rel); o = have.get(rel.lower())
                    if o: name, title, art, why = o[:4]                                     # 前からある曲は、今の名前のまま
                    else:
                        if titles is None: titles = s.titles()
                        if m and int(m[1]) in titles: title, art = titles[int(m[1])]; why = '同じ番号の別バージョン' if m[2] else '同じ番号'; name = name[:-4] + '_' + BAD.sub('_', title).rstrip('. ') + '.ogg'
                if kind in ('音楽', 'ボイス'):
                    try: sec, rate, ch = jobs.ogg(d)
                    except Exception as e: s.bad.append(f'{kind} {rel}: {e}'); continue
                r = s.put(src, os.path.join(s.root, kind, name))
                if not r: continue
                s.log(kind, name, r); s.st['media'][k] = s.cur['media'][k]
                if kind == '音楽': rows[kind].append([name, title, art, why, rel, f'{int(sec) // 60}:{int(sec) % 60:02d}', round(sec, 1), rate, ch, round(len(d) / 2**20, 2)])
                if kind == 'ボイス': rows[kind].append([name, round(sec, 2)])
            if packs: s.packs(packs, rows)
        finally:
            s.add_rows(os.path.join(s.root, '音楽一覧.csv'), ['ファイル', '曲名', '作曲', '曲名の根拠', '元のファイル名', '長さ', '秒', 'サンプリングHz', 'ch', 'MB'], rows['音楽'])
            s.add_rows(os.path.join(s.root, 'ボイス一覧.csv'), ['ファイル', '秒'], rows['ボイス'])
            s.add_rows(os.path.join(s.root, 'ボイスのフォルダ一覧.csv'), ['フォルダ', 'キャラクター', '衣装', '本数'], rows['フォルダ'])
    def packs(s, keys, rows):
        """キャラクターごとの zip に入ったボイス（暗号がかかっている）: 中の音を 1 つずつ、zip と同じ名前のフォルダに入れる"""
        import jobs
        who = s.voice_who(); dst = lambda k: os.path.join(s.root, s.mfile[k][0], s.mfile[k][1][:-4].replace('/', '\\'))
        with Pool(nproc(len(keys), 12, 0.3)) as p:
            for k, files, e in p.imap_unordered(jobs.voice, [(k, s.mfile[k][2], s.cur['media'][k], os.path.basename(s.mfile[k][1]), dst(k)) for k in keys]):
                kind, rel, _ = s.mfile[k]; d = rel[:-4].replace('/', '\\'); got = [r for _, r, _ in files]
                if e: s.bad.append(f'{kind} {rel}: {e[:200]}'); continue
                rows[kind] += [[f'{d}\\{n}', sec] for n, r, sec in files if r]; s.bad += [f'{kind}\\{d}\\{n}: 書きこめませんでした（ほかのソフトで開いていませんか？）' for n, r, _ in files if not r]
                for w, x in (('新', s.new), ('変', s.up)):
                    if w in got: x[kind].append(f'{d}（{got.count(w)}本）')
                if None not in got: s.st['media'][k] = s.cur['media'][k]; rows['フォルダ'].append([d, *who(d), len(got)])
    def voice_who(s):
        """ボイスのフォルダの名前（JP_Airi など）→ (キャラクター, 衣装)。分からなければ ('', '')"""
        rows, st, npc, _ = s.cast(); st = dict(st)
        for k, x in list(st.items()): st.setdefault(k.replace('_', ''), x)      # JP_AruNewyear ← aru_newyear
        def f(d):
            ch, cos, _ = s.who(re.sub(r'^jp_', '', d.replace('/', '\\').split('\\')[-1].lower()), rows, st, npc); return ('', '') if ch == '名前不明' else (ch, cos)
        return f
    def titles(s):
        b = s.fetch('曲名.txt', 'https://bluearchive.wiki/w/index.php?title=Music&action=raw'); out = {}
        clean = lambda t: re.sub(r"'{2,}|<[^>]+>", '', re.sub(r'\[\[(?:[^|\]]*\|)?([^\]]*)\]\]', r'\1', t)).strip()
        for m in re.finditer(r'\{\{Track\s*\|(.*?)\}\}', (b or b'').decode('utf-8', 'replace'), re.S):
            f = {k.strip(): v.strip() for k, v in (x.split('=', 1) for x in m[1].split('|') if '=' in x)}; t = clean(f.get('Title', ''))
            if f.get('Id', '').isdigit() and t and not re.fullmatch(r'Theme \d+', t): out[int(f['Id'])] = (t, clean(f.get('Artist', '')))
        return out

    # ---- 立ち絵
    def who(s, k, rows, st, npc):
        """元の名前 → (キャラクター, 衣装, 生徒の表の名前)"""
        x = st.get(k) or st.get(k + '_01')
        if k in s.hand(): return (*s.hand()[k], s.full(x) if x else '')
        if k in s.table(): return (*s.table()[k], s.full(x) if x else '')
        if x:
            f = s.full(x); m = re.fullmatch(r'(.+?)（(.+)）', f); return (*((m[1], m[2]) if m else (f, '通常')), f)
        base = re.sub(r'_(robber|mask|noweapon)$', '', k); n = npc.get(k) or npc.get(base); y = st.get(base)
        if y and not n: return s.full(y), '通常', ''
        if not n: return '名前不明', k, ''
        n = BAD.sub('_', n.most_common(1)[0][0]).replace(' ', '_'); full = collections.defaultdict(set)
        for r in rows: full[re.sub(r'^.*?([ァ-ヶー]+(＊テラー)?)$', r'\1', r[1])].add(r[1])
        for z in st.values(): f = re.sub(r'（.*', '', s.full(z)); full[re.sub(r'^.*?([ァ-ヶー]+(＊テラー)?)$', r'\1', f)].add(f)
        return (next(iter(full[n])) if len(full.get(n, ())) == 1 else n), '通常', ''
    def cast(s):
        """→ (立ち絵一覧の行, 生徒の表, 登場人物の表, 元の名前 → 一覧の行)"""
        rows = s.rows(os.path.join(s.root, '立ち絵一覧.csv'))[1:]; st = {}
        for x in s.students():
            for n in (x['DevName'], x['PathName']): st.setdefault(n.lower(), x)
        return rows, st, s.npcs(), {rawname(r[3]): r for r in rows if '更新' not in r[2]}
    # ---- メモロビ（メモリアルロビー）
    def lobby_who(s, g, rows, st, npc):
        """元の名前（airi_home など）→ (キャラクター, 衣装)"""
        k = re.sub(r'_home$', '', g.lower()); more = ''
        m = re.fullmatch(r'lobby(.+)_multi', k)
        if m: k, more = m[1], '複数人'
        elif re.fullmatch(r'[a-z_]+0', k): k, more = k[:-1], '別版'
        k = {'hihumi': 'hifumi'}.get(k, k); ch, cos, _ = s.who(k, rows, st, npc)
        return ch, (more if cos == '通常' else f'{cos}・{more}') if more else cos
    def lobby(s, keys):
        import jobs, render
        if 'nobrowser' in s.memo: return
        from PIL import Image
        raw = os.path.join(s.work, 'メモロビの元'); a1 = os.path.join(s.work, '描いたメモロビ')
        with Pool(nproc(len(keys), 6, 0.9)) as p: index = dict(p.imap_unordered(jobs.spine, [(k, [os.path.join(s.B, n) for n in s.cur['lobby'][k]], raw) for k in keys]))
        for k, v in list(index.items()):
            e = [x for x in v if x.startswith('ERROR')]
            if e: s.bad.append(f'メモロビ {k}: {e[0][:200]}'); del index[k]; continue
            at = [x for x in v if '.atlas' in x]; sk = [x for x in v if '.skel' in x]
            if len(at) == len(sk) == 1 and at[0].split('.atlas')[0].lower() != sk[0].split('.skel')[0].lower():      # 名前の付けまちがい（佐天涙子）
                n = at[0].split('.atlas')[0] + '.skel'; d = os.path.join(raw, jobs.safe(k)); os.replace(os.path.join(d, sk[0]), os.path.join(d, n)); index[k] = [x for x in v if x != sk[0]] + [n]
        try: r1 = render.draw(raw, index, a1, 'page_lobby.html', s.work, 3)
        except render.NoBrowser as e: s.memo['nobrowser'] = 1; s.bad.append(f'メモロビ: {e}'); return
        lst = os.path.join(s.root, 'メモロビ一覧.csv'); have = s.rows(lst)[1:]; by = {r[3].lower(): r for r in have}; used = {r[0].lower() for r in have}; rows, st, npc, _ = s.cast(); add = []
        def pixels(a, b):
            try: x, y = Image.open(a).convert('RGB'), Image.open(b).convert('RGB')
            except Exception: return False
            return x.size == y.size and x.tobytes() == y.tobytes()
        try:
            for g in sorted(index):
                r = r1[g]; f = os.path.join(a1, jobs.safe(g), 'lobby.png')
                if 'error' in r or not os.path.exists(f): s.bad.append(f'メモロビ {g}: ' + (r.get('error') or '描けていません')[:200]); continue
                im = Image.open(f).convert('RGBA'); a = im.getchannel('A').point(lambda v: 255 if v > 170 else 0); w, h = im.size; x0, y0, x1, y1 = 0, 0, w, h
                full = lambda *b: a.crop(b).resize((1, 1), Image.BOX).getpixel((0, 0)) >= 140                      # 背景のない端は切る
                while x1 - x0 > w // 2 and not full(x0, y0, x0 + 4, y1): x0 += 4
                while x1 - x0 > w // 2 and not full(x1 - 4, y0, x1, y1): x1 -= 4
                while y1 - y0 > h // 2 and not full(x0, y0, x1, y0 + 4): y0 += 4
                while y1 - y0 > h // 2 and not full(x0, y1 - 4, x1, y1): y1 -= 4
                z = Image.new('RGBA', im.size, (0, 0, 0, 255)); z.alpha_composite(im); z = z.crop((x0, y0, x1, y1)).convert('RGB'); z.save(f)
                o = by.get(g.lower())
                if o: base, ch, cos = o[:3]
                else:
                    ch, c0 = s.lobby_who(g, rows, st, npc); cos = c0; i = 2
                    while f'{ch}_{cos}'.lower() in used: cos = f'{c0}{i}'; i += 1
                    base = f'{ch}_{cos}'; used.add(base.lower())
                q = s.put(f, os.path.join(s.root, 'メモロビ', base + '.png'), pixels)
                if not q: continue
                s.log('メモロビ', base, q); add.append([base, ch, cos, g, *z.size]); s.st['lobby'][g] = s.cur['lobby'][g]
        finally: s.add_rows(lst, ['ファイル', 'キャラクター', '衣装', '元の名前', '幅', '高さ'], add)
    def spine(s, keys):
        import jobs, render
        if 'nobrowser' in s.memo: return
        from PIL import Image
        raw = os.path.join(s.work, '立ち絵の元'); a1 = os.path.join(s.work, '描いた絵'); a2 = os.path.join(s.work, '描いた絵_別スキン')
        with Pool(nproc(len(keys), 8, 0.7)) as p: index = dict(p.imap_unordered(jobs.spine, [(k, [os.path.join(s.B, n) for n in s.cur['spine'][k]], raw) for k in keys]))
        for k, v in list(index.items()):
            e = [x for x in v if x.startswith('ERROR')]
            if e: s.bad.append(f'立ち絵 {k}: {e[0][:200]}'); del index[k]
        try: r1 = render.draw(raw, index, a1, 'page.html', s.work)
        except render.NoBrowser as e: s.memo['nobrowser'] = 1; s.bad.append(f'立ち絵: {e}'); return
        multi = {k: v for k, v in index.items() if len(r1[k].get('skins', [])) > 1}
        r2 = render.draw(raw, multi, a2, 'page_skins.html', s.work) if multi else {}
        lst = os.path.join(s.root, '立ち絵一覧.csv'); rows, st, npc, byold = s.cast(); used = {r[0].lower() for r in rows}; add = []; add2 = []
        def pixels(a, b):
            try: x, y = Image.open(a).convert('RGBA'), Image.open(b).convert('RGBA')
            except Exception: return False
            return x.size == y.size and x.tobytes() == y.tobytes()
        try:
            for g in sorted(index):
                r = r1[g]; k = re.sub(r'_spr$', '', g); d1 = os.path.join(a1, jobs.safe(g)); d2 = os.path.join(a2, jobs.safe(g))
                if 'error' in r or r2.get(g, {}).get('error'): s.bad.append(f'立ち絵 {k}: ' + (r.get('error') or r2[g]['error'])[:200]); continue
                fs = sorted(os.listdir(d1)) if os.path.isdir(d1) else []; fs2 = sorted(os.listdir(d2)) if os.path.isdir(d2) else []
                want = sum('same' not in o for o in r['out']); err = None
                for f in fs:
                    im = Image.open(os.path.join(d1, f)); im.load()
                    if im.size != (r['w'], r['h']) or not im.convert('RGBA').getchannel('A').getbbox(): err = f'{f} がうまく描けていません'
                if err or not fs or len(fs) != want: s.bad.append(f'立ち絵 {k}: ' + (err or f'{want} 枚のうち {len(fs)} 枚しか描けていません')); continue
                o = byold.get(k.lower()); m = ''
                if o: base = o[0]                                                          # 前からある立ち絵: 同じ名前のファイルに上書き
                else:
                    ch, c0, jp = s.who(k.lower(), rows, st, npc); cos = c0; i = 2; old = f'{k}_{jp}' if jp else k
                    while f'{ch}_{cos}'.lower() in used: cos = f'{c0}{i}'; i += 1
                    base = f'{ch}_{cos}'; used.add(base.lower()); m = os.path.join(s.data, '立ち絵_元の名前') if s.data else ''; m = os.path.join(m, old) if m and os.path.isdir(m) else ''
                d = os.path.join(s.root, '立ち絵', base); got = []; names = set()
                for sd, sub, ff in ((d1, '', fs), (d2, '別スキン', fs2)):
                    for f in ff:
                        q = os.path.join(d, sub, f'{base}_{f}'); names.add(os.path.normcase(q)); got.append(s.put(os.path.join(sd, f), q, pixels))
                        if m and got[-1]: os.makedirs(os.path.join(m, sub), exist_ok=True); z = os.path.join(m, sub, f); os.path.exists(z) or link(q, z)
                if None in got: continue
                n = len(got) - got.count('同')
                if o:
                    left = [f for p, _, ff in os.walk(d) for f in ff if f.endswith('.png') and os.path.normcase(os.path.join(p, f)) not in names]
                    if n: s.up['立ち絵'].append(f'{base}（{n}枚）')
                    if left: s.note.append(f'{base}: ゲームからなくなった絵 {len(left)} 枚は、消さずに残しました（' + '、'.join(left[:8]) + ('…' if len(left) > 8 else '') + '）')
                else:
                    s.new['立ち絵'].append(f'{base}（{len(got)}枚）'); add.append([base, ch, cos, old]); c = collections.Counter(f.split('__')[0] for f in fs2)
                    add2.append([old, jp, len(fs), r['w'], r['h'], ' '.join(o['name'] for o in r['out'] if 'same' not in o), ' '.join(f"{o['name']}={o['same']}" for o in r['out'] if 'same' in o), ' '.join(f'{a}({n}枚)' for a, n in c.items())])
                s.st['spine'][g] = s.cur['spine'][g]
        finally:
            s.add_rows(lst, ['フォルダ', 'キャラクター', '衣装', '元のフォルダ'], add)
            if s.data and os.path.isdir(os.path.join(s.data, '立ち絵_元の名前')): s.add_rows(os.path.join(s.data, '立ち絵_元の名前一覧.csv'), ['フォルダ', '名前', '枚数', '幅', '高さ', '表情', '同じ絵なので省いたもの', '別スキン'], add2)
    def rename(s):
        """「名前の手直し.txt」に書いた名前と、前は分からなかった名前を付け直す"""
        lst = os.path.join(s.root, '立ち絵一覧.csv'); rows = s.rows(lst); key = lambda r: rawname(r[3]); H = s.hand()
        todo = [r for r in rows[1:] if '更新' not in r[2] and (r[1] == '名前不明' or (key(r) in H and tuple(r[1:3]) != H[key(r)]))]
        if not todo: return
        st = {n.lower(): x for x in s.students() for n in (x['DevName'], x['PathName'])}; npc = s.npcs(); used = {r[0].lower() for r in rows[1:]}; n = 0
        for r in todo:
            ch, c0, _ = s.who(key(r), rows[1:], st, npc)
            if ch == '名前不明': continue
            cos = c0; i = 2
            while f'{ch}_{cos}'.lower() in used: cos = f'{c0}{i}'; i += 1
            a = os.path.join(s.root, '立ち絵', r[0]); b = os.path.join(s.root, '立ち絵', f'{ch}_{cos}')
            if not os.path.isdir(a) or os.path.exists(b): continue
            for q, _, fs in os.walk(a):
                for f in fs:
                    if f.startswith(r[0] + '_'): os.rename(os.path.join(q, f), os.path.join(q, f'{ch}_{cos}' + f[len(r[0]):]))
            os.rename(a, b); s.new['名前を付け直した立ち絵'].append(f'{r[0]} → {ch}_{cos}'); r[:3] = [f'{ch}_{cos}', ch, cos]; used.add(r[0].lower()); n += 1
        if n: s.write_rows(lst, rows)

    def rename_music(s):
        lst = os.path.join(s.root, '音楽一覧.csv'); rows = s.rows(lst); todo = [r for r in rows[1:] if not r[1] and r[0] == r[4] and re.match(r'Theme_(\d+)(_.+)?\.ogg$', r[0])]
        ti = s.titles() if todo else {}; n = 0
        for r in todo:
            m = re.match(r'Theme_(\d+)(_.+)?\.ogg$', r[0]); x = ti.get(int(m[1]))
            if not x: continue
            f = r[0][:-4] + '_' + BAD.sub('_', x[0]).rstrip('. ') + '.ogg'; a, b = (os.path.join(s.root, '音楽', y) for y in (r[0], f))
            if os.path.exists(a) and not os.path.exists(b): os.rename(a, b); s.new['曲名が分かった音楽'].append(f'{r[0]} → {f}'); r[:4] = [f, x[0], x[1], '同じ番号の別バージョン' if m[2] else '同じ番号']; n += 1
        if n: s.write_rows(lst, rows)
    def write_rows(s, p, rows):
        with open(p + '.tmp', 'w', encoding='utf-8-sig', newline='') as f: w = csv.writer(f); w.writerow(rows[0]); w.writerows(sorted(rows[1:], key=lambda r: r[0].lower()))
        os.replace(p + '.tmp', p)

    # ---- 効果音
    def sfx(s, names):
        import jobs, sfxname
        tmp = os.path.join(s.work, '効果音'); os.makedirs(tmp, exist_ok=True); lst = os.path.join(s.root, '効果音一覧.csv'); rows = s.rows(lst)[1:]
        have = {r[3].lower(): r for r in rows}; used = {(r[0] + '\\' + r[1]).lower() for r in rows}
        lst2, st, npc, byold = s.cast(); label = {}                                              # 立ち絵を取り出していなくても、音には名前が付くようにする
        for g in s.cur['spine']: k = re.sub(r'_spr$', '', g).lower(); r = byold.get(k); label[k] = tuple(r[1:3]) if r else s.who(k, lst2, st, npc)[:2]
        label = {**s.table(), **{k: v for k, v in label.items() if v[0] != '名前不明'}}; sfxname.setup([{'元のフォルダ': k, 'キャラクター': a, '衣装': b} for k, (a, b) in label.items()], s.students())
        date = lambda n: (re.search(r'(\d{4}-\d\d-\d\d)_assets_all', n) or [0, ''])[1]
        with Pool(nproc(len(names), 8, 0.7)) as p: res = sorted(p.imap_unordered(jobs.sfx, [(i, n, tmp) for i, n in enumerate(names)]), key=lambda r: (date(r[0]), r[0]))
        best = {}; ok = []
        for n, clips, e in res:
            if e: s.bad.append(f'効果音 {n}: {e[:200]}'); continue
            ok.append(n)
            for rel, nm, f in clips:
                sub = re.sub(r'^Assets/_MX/(AddressableAsset/)?', '', rel, flags=re.I); r = '\\'.join([jobs.fsafe(x) for x in sub.split('/') if x] + [jobs.fsafe(nm) + '.wav']); best[r.lower()] = (r, f, n)
        mirror = os.path.join(s.data, '効果音_英語名') if s.data else ''; mirror = mirror if os.path.isdir(mirror) else ''; add = []; add2 = []; fail = set()
        try:
            for k, (r, f, bn) in sorted(best.items()):
                o = have.get(k)
                if o: out, t = o[0], o[1][:-4]                                               # 前からある音: 同じ名前のファイルに上書き
                else:
                    out, nm = sfxname.name(r); t = nm; i = 2
                    while f'{out}\\{t}.wav'.lower() in used: t = f'{nm}（別{i}）'; i += 1
                    used.add(f'{out}\\{t}.wav'.lower())
                q = os.path.join(s.root, '効果音', out, t + '.wav'); x = s.put(f, q)
                if not x: fail.add(bn); continue
                sec, rate, ch = jobs.wav_info(f); s.log('効果音', f'{out}\\{t}', x); add.append([out, t + '.wav', sec, o[3] if o else r])
                if mirror and not o:
                    z = os.path.join(mirror, r); os.makedirs(os.path.dirname(z), exist_ok=True); add2.append([r, sec, rate, ch])
                    if not os.path.exists(z): link(q, z)
        finally:
            s.add_rows(lst, ['フォルダ', '名前', '秒', '元のファイル'], add, 1)
            if mirror: s.add_rows(os.path.join(s.data, '効果音_英語名一覧.csv'), ['ファイル', '秒', 'サンプリングHz', 'ch'], add2)
        s.st['sfx'] = sorted(set(s.st['sfx']) | (set(ok) - fail))

    # ---- 3D
    def chara(s, keys):
        import jobs
        tmp = os.path.join(s.work, '3D'); os.makedirs(tmp, exist_ok=True); by = {}; head = ['ファイル', '名前', 'メッシュ数', 'スキン付き', 'ポリゴン数', 'テクスチャ数', 'アニメーション数', '口を焼き込み', '口の切り替え数', 'シェイプキー', 'MB']; rows = []
        for x in s.students():
            for n in (x['DevName'], x['PathName']): by.setdefault(n.lower(), s.full(x))
        old = {f[:-4].lower(): (c, f[:-4]) for c in ('その他', '生徒') if os.path.isdir(os.path.join(s.root, '3Dモデル', c)) for f in os.listdir(os.path.join(s.root, '3Dモデル', c)) if f.endswith('.glb')}
        try:
            with Pool(nproc(len(keys), 5, 1.5), maxtasksperchild=6) as p:
                for x, res in p.imap_unordered(jobs.chara3d, [(k, tmp) for k in keys]):
                    fail = [r for r in res if 'error' in r]
                    for r in fail: s.bad.append(f'3Dモデル {x}: {r["error"][:200]}')
                    k = x.lower(); jp = by.get(k) or by.get(re.sub(r'_original$', '', k)); cat = '生徒' if jp else 'その他'; good = not fail
                    if not jp and re.match(r'ch\d{4}_', k): jp = by.get(k[:6])
                    for r in res:
                        if not r.get('file'): continue
                        n0 = r['base'] if r['base'].lower() == k else f"{x}_{r['base']}"; c, n = cat, n0 + (f'_{jp}' if jp else '')
                        for y in old:                                                       # 前からあるモデル: 今の名前のファイルに上書き
                            if y == n0.lower() or (y.startswith(n0.lower() + '_') and ord(y[len(n0) + 1]) > 127): c, n = old[y]; break
                        q = os.path.join(s.root, '3Dモデル', c, n + '.glb'); z = s.put(r['file'], q); os.remove(r['file'])
                        if not z: good = False; continue
                        s.log('3Dモデル', f'{c}\\{n}', z)
                        rows.append([f'{c}\\{n}.glb', n[len(n0) + 1:], r['meshes'], r['skinned'], r['tris'], r['textures'], r.get('animations', 0), r.get('mouth_baked', 0), r.get('mouth_shapes', 0), r.get('morphs', 0), round(os.path.getsize(q) / 1e6, 2)])
                    if good: s.st['chara'][x] = s.cur['chara'][x]; s.used(x, res)
        finally: s.add_rows(os.path.join(s.root, '3Dモデル一覧.csv'), head, rows)
    H3 = ['ファイル', '元データ', 'メッシュ数', 'ポリゴン数', 'テクスチャ数', 'MB']
    def scene(s, keys):
        import jobs
        tmp = os.path.join(s.work, 'ステージ'); os.makedirs(tmp, exist_ok=True); rows = []
        try:
            with Pool(nproc(len(keys), 5, 1.5), maxtasksperchild=6) as p:
                for r in p.imap_unordered(jobs.scene, [(os.path.join(s.B, s.cur['scene'][k][-1]), os.path.join(tmp, jobs.fsafe(k) + '.glb'), k) for k in keys]):
                    k = r['name']; n = jobs.fsafe(k)
                    if 'error' in r: s.bad.append(f'ステージ {k}: {r["error"][:200]}'); continue
                    if r['file']:
                        q = os.path.join(s.root, '3Dモデル', 'ステージ', n + '.glb'); z = s.put(r['file'], q); os.remove(r['file'])
                        if not z: continue
                        s.log('ステージ', n, z); rows.append([f'ステージ\\{n}.glb', r['src'], r['meshes'], r['tris'], r['textures'], round(os.path.getsize(q) / 1e6, 2)])
                    s.st['scene'][k] = s.cur['scene'][k]; s.used(k, [r])
        finally: s.add_rows(os.path.join(s.root, '3Dモデル_ステージ一覧.csv'), s.H3, rows)
    def prop(s, jp, ns):
        import jobs
        tmp = os.path.join(s.work, jp); rows = []; args = []
        for i, n in enumerate(ns): t = os.path.join(tmp, str(i)); os.makedirs(t, exist_ok=True); args.append((os.path.join(s.B, n), t, set()))
        try:
            with Pool(nproc(len(ns), 4, 1.5), maxtasksperchild=4) as p:
                for bn, res in p.imap_unordered(jobs.props, args):
                    good = True
                    for r in res:
                        if 'error' in r: s.bad.append(f'{jp} {r["name"]}: {r["error"][:200]}'); good = False; continue
                        if not r['file']: continue                                          # 形のない物（目印だけ）
                        q = os.path.join(s.root, '3Dモデル', jp, r['name'] + '.glb'); z = s.put(r['file'], q); os.remove(r['file'])
                        if not z: good = False; continue
                        s.log(jp, r['name'], z); rows.append([f"{jp}\\{r['name']}.glb", r['src'], r['meshes'], r['tris'], r['textures'], round(os.path.getsize(q) / 1e6, 2)])
                    if good: s.st['prop'] = sorted(set(s.st['prop']) | {bn}); s.used(bn, res)
        finally: s.add_rows(os.path.join(s.root, f'3Dモデル_{jp}一覧.csv'), s.H3, rows)

    # ---- 増えたもの・変わったものの一覧
    def items(s):
        """→ [(種類, 番号, '増えた' / '変わった' / '')]"""
        out = [(s.mfile[k][0], k, w) for w, v in zip(('増えた', '変わった'), s.diff('media')) for k in v]
        for kind, x in (('立ち絵', 'spine'), ('メモロビ', 'lobby'), ('3Dモデル', 'chara'), ('ステージ', 'scene')): out += [(kind, k, w) for w, v in zip(('増えた', '変わった'), s.diff(x)) for k in v]
        a, b = set(s.st['sfx']), {n for n in s.st['prop'] if not s.stale(n)}
        out += [('効果音', n, '') for n in s.cur['sfx'] if n not in a] + [('カフェ家具' if n.startswith('cafe-') else '障害物', n, '') for n in s.cur['prop'] if n not in b]
        return sorted(out, key=lambda r: (ORDER.index(r[0]), r[2] == '変わった', r[1]))
    def mb(s, kind, k): return os.path.getsize(s.mfile[k][2]) / 1e6 if kind in KINDS else MB[kind]
    def write_list(s, its, p):
        """画面用の一覧: 種類 <TAB> 番号 <TAB> 増えた・変わった <TAB> 表示する名前 <TAB> だいたいの大きさ（MB）"""
        rows, st, npc, byold = s.cast() if any(k in ('立ち絵', 'メモロビ', '3Dモデル') for k, _, _ in its) else ([], {}, {}, {}); mus = {r[4].lower(): r[0] for r in s.rows(os.path.join(s.root, '音楽一覧.csv'))[1:]}
        vw = s.voice_who() if any(k.endswith('.zip') for kind, k, _ in its if kind == 'ボイス') else None
        def pack(k):
            """キャラクターごとのボイス → 天童アリス（メイド）　JP_CH0200（まとめて 63 本）"""
            import zipfile
            rel = s.mfile[k][1][:-4]; ch, cos = vw(rel)
            try:
                with zipfile.ZipFile(s.mfile[k][2]) as z: n = f'（まとめて {sum(not i.is_dir() for i in z.infolist())} 本）'
            except Exception: n = '（まとめて）'
            return (ch + (f'（{cos}）' if cos != '通常' else '') + '　' if ch else '') + rel + n
        def label(kind, k):
            if kind == 'ボイス' and k.endswith('.zip'): return pack(k)
            if kind in KINDS: rel = s.mfile[k][1]; return mus.get(rel.lower(), rel) if kind == '音楽' else rel
            if kind == 'メモロビ': ch, cos = s.lobby_who(k, rows, st, npc); return (ch + (f'（{cos}）' if cos != '通常' else '') + '　' if ch != '名前不明' else '') + k
            if kind not in ('立ち絵', '3Dモデル'): return k
            y = re.sub(r'_spr$', '', k); b = y.lower() if kind == '立ち絵' else re.sub(r'_original$', '', y.lower())
            if b in byold: ch, cos = byold[b][1:3]
            elif kind == '立ち絵' or b in st: ch, cos, _ = s.who(b, rows, st, npc)
            else: return y
            return y if ch == '名前不明' else ch + (f'（{cos}）' if cos != '通常' else '') + f'　{y}'
        with open(p, 'w', encoding='utf-8', newline='\n') as f: f.writelines('\t'.join((kind, k, w, label(kind, k), f'{s.mb(kind, k):.2f}')) + '\n' for kind, k, w in its)

_tls = []
def tls():
    """Windows に入っている証明書に、certifi の証明書を足す（入れたばかりの Windows には、足りないことがある）"""
    if not _tls:
        c = ssl.create_default_context(); _tls.append(c)
        try: import certifi; c.load_verify_locations(certifi.where())
        except Exception: pass
    return _tls[0]
def rawname(x): return re.sub(r'_[^A-Za-z0-9_].*$', '', x).lower()
def link(a, b):
    try: os.link(a, b)
    except OSError: shutil.copyfile(a, b)
def same_file(a, b): return os.path.getsize(a) == os.path.getsize(b) and open(a, 'rb').read() == open(b, 'rb').read()
def running(name):
    o = subprocess.run(['tasklist', '/FI', f'IMAGENAME eq {name}', '/FO', 'CSV', '/NH'], capture_output=True).stdout.decode('mbcs', 'replace'); return name.lower() in o.lower()

def main():
    ap = argparse.ArgumentParser(); [ap.add_argument('--' + x) for x in ('pick', 'list', 'game', 'root', 'data', 'state')]
    a = ap.parse_args(); t = T(a); t0 = time.time(); see = bool(a.list)
    if not os.path.isdir(t.B) or not os.path.exists(os.path.join(t.R, 'Catalog', 'MediaCatalog.bytes')): print('ゲームのデータが見つかりません:', t.game, '\n「場所の設定」で、日本版ブルアカ（PC版）のフォルダを選んでください。ゲームを一度も動かしていないときは、先にゲームのダウンロードを終わらせてください。'); return 1
    if not os.path.isdir(t.root):
        if not t.first: print('素材のフォルダが見つかりません:', t.root, '\n動かしたときは、「場所の設定」で新しい場所を選んでください。'); return 1
        try: os.makedirs(t.root)
        except OSError as e: print('素材のフォルダを作れませんでした:', t.root, e.strerror); return 1
    if len(t.root) + LONGEST > 259: print(f'素材のフォルダの場所が長すぎます（{len(t.root)} 文字。{259 - LONGEST} 文字まで）:', t.root, '\n「場所の設定」で、D:\\BlueArchive_素材 のような短い場所を選んでください。'); return 1
    if running('BlueArchive.exe'): print('ブルアカが動いています。更新を終わらせて、ゲームを閉じてから、もう一度ためしてください。'); return 1
    lockp = os.path.join(t.keep, '_実行中'); import msvcrt; lock = open(lockp, 'a+'); lock.seek(0)
    try: msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError: print('このツールは、もう 1 つ動いています。'); return 1
    shutil.rmtree(t.work, ignore_errors=True)               # 前に途中でやめたときの残り
    if not see:
        if shutil.disk_usage(t.keep).free < 5e9: print('このツールがあるドライブの空き容量が 5GB より少ないので、やめます。'); return 1
        for p in glob.glob(os.path.join(glob.escape(t.root), '*一覧.csv')) + (glob.glob(os.path.join(glob.escape(t.data), '*一覧.csv')) if t.data else []):
            try: open(p, 'r+b').close()
            except PermissionError: print('開いている一覧を閉じてから、もう一度ためしてください:', os.path.basename(p)); return 1
    fresh = max((e.stat().st_mtime for d in (t.B, t.R, os.path.join(t.B, 'Catalog'), os.path.join(t.R, 'Catalog')) if os.path.isdir(d) for e in os.scandir(d) if e.is_file()), default=0)
    if time.time() - fresh < 90: print('ゲームの更新がまだ続いているようです。ダウンロードが終わってから 2 分ほど待って、もう一度ためしてください。'); return 1
    print('ゲームのデータを調べています…', flush=True); t.scan()
    if t.miss: print(f'  まだダウンロードされていない素材が {t.miss} 個あります（次の回に取り出します）')
    if t.first and see: print('はじめてなので、いまゲームに入っているものが全部出ます。全部取り出すと、とても大きくなります。いらないものは、チェックを外してください。')
    its = t.items()
    if a.list: t.write_list(its, a.list); return 0
    if a.pick: want = {tuple(l.rstrip('\n').split('\t')[:2]) for l in open(a.pick, encoding='utf-8-sig')}; its = [x for x in its if x[:2] in want]
    need = sum(t.mb(k, n) for k, n, _ in its) / 1e3; free = shutil.disk_usage(t.root).free / 1e9
    if free < need + 2: print(f'空き容量が足りません。だいたい {need:.0f}GB いりますが、空きは {free:.0f}GB です。選ぶものを減らすか、「場所の設定」で別のドライブを選んでください。'); return 1
    by = collections.defaultdict(list); [by[k].append(n) for k, n, _ in its]
    shutil.rmtree(t.work, ignore_errors=True); os.makedirs(t.work); os.environ['BA_B'] = t.B
    def step(label, fn, *x):
        t1 = time.time(); print(f'{label} …', flush=True)
        try: fn(*x)
        except Exception as e:
            t.bad.append(f'{label}: {e!r}')
            with open(os.path.join(t.keep, 'エラーの記録.txt'), 'a', encoding='utf-8') as f: f.write(f'{datetime.datetime.now()} {label}\n{traceback.format_exc()}\n')
        t.save(); print(f'  終わり（{time.time() - t1:.0f}秒）', flush=True)
    def parts(kind, n, fn, *x):
        """少しずつ取り出して、そのたびに記録する（途中でやめても、続きからできる）"""
        ks = by[kind]
        for i in range(0, len(ks), n): b = ks[i:i + n]; step(kind + (f' {i + 1}～{i + len(b)}（全部で {len(ks)}）' if len(ks) > n else f'（{len(ks)} 件）'), fn, *x, b); tick(kind, sum(t.mb(kind, k) for k in b))
    try:
        for k in KINDS: parts(k, 400, t.media)
        parts('立ち絵', 24, t.spine); parts('メモロビ', 24, t.lobby)
        for fn in (t.rename, t.rename_music):
            try: fn()
            except Exception as e: t.bad.append(f'名前の付け直し: {e!r}')
        parts('効果音', 10**9, t.sfx)                      # 同じ音がいくつものファイルに入っていて、新しいほうを選ぶので、分けない
        if any(by[k] for k in ORDER[7:]): step('3Dの準備（部品の表づくり）', t.cab)
        parts('3Dモデル', 40, t.chara); parts('ステージ', 30, t.scene)
        for k in ORDER[9:]: parts(k, 120, t.prop, k)
    finally: shutil.rmtree(t.work, ignore_errors=True)
    # ---- まとめ
    L = [f'取り出しの結果  {datetime.datetime.now():%Y-%m-%d %H:%M}（{(time.time() - t0) / 60:.1f}分）', f'入れた場所: {t.root}', '']; n, u = (sum(map(len, x.values())) for x in (t.new, t.up))
    if not n and not u: L.append('足したものも、上書きしたものもありません。')
    for title, x in ((f'足したもの: {n} 個', t.new), (f'新しい中身で上書きしたもの: {u} 個', t.up)):
        if any(x.values()): L.append(title)
        for k, v in x.items(): L += [f'[{k}] {len(v)}'] + ['  ' + y for y in sorted(v)] if v else []
    if t.note: L += ['', 'お知らせ'] + ['  ' + x for x in t.note]
    if t.bad: L += ['', f'うまくいかなかったもの: {len(t.bad)}（次に動かしたとき、また一覧に出ます）'] + ['  ' + x for x in t.bad]
    rp = os.path.join(t.keep, f'結果_{datetime.datetime.now():%Y-%m-%d_%H%M%S}.txt')
    with open(rp, 'w', encoding='utf-8-sig') as f: f.write('\n'.join(L) + '\n')
    print('\n' + '\n'.join(x if len(x) < 400 else x[:400] + '…' for x in L)); return 2 if t.bad else 0

if __name__ == '__main__': sys.exit(main())
