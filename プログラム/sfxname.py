"""効果音の英語名から、日本語の名前と入れるフォルダを決める。言葉を足したいときは words.txt に「英語=日本語」を 1 行ずつ書く。"""
import os, re, csv, collections
D = os.path.dirname(os.path.abspath(__file__))
who = {}; first = {}
def lab(n, c): return n if c in ('', '通常') else f'{n}（{c}）'
def setup(tachie_rows, students):
    """tachie_rows: 立ち絵一覧.csv の行 / students: 生徒の一覧（公開データ）"""
    who.clear(); first.clear()
    for r in tachie_rows: who[re.sub(r'_[^A-Za-z0-9_].*$', '', r['元のフォルダ']).lower()] = lab(r['キャラクター'], r['衣装'])
    for s in students:
        fam = s.get('FamilyName') or ''
        who.setdefault(s['DevName'].lower(), fam + s['Name'] if fam and not s['Name'].startswith(fam) else s['Name'])
    who['np0283'] = '吉野ニコ（エプロン）'; who['ch0355'] = '春原シュン（水着）'; who.setdefault('ch0217', 'CH0217'); who['ch0217_'] = who['ch0217']; who['ch217'] = who['ch0217']; who['ch100'] = 'CH100'; who['ch0076'] = '旗見エリカ'; who['ch0126'] = '秋泉モミジ'
    who['saya_casual'] = '薬子サヤ（私服）'; who['shiroko_ridingsuit'] = '砂狼シロコ（ライディング）'
    first.update({k: n for k, n in who.items() if re.fullmatch(r'[a-z]+', k) and k not in ('mai', 'sora', 'peroro', 'maestro', 'blacksuit', 'shinon', 'pmcdirector', 'shibasekimaster', 'utahaturret', 'rin')})
NPC = {'Binah_Original': 'ビナー', 'BoxCat': 'ネロ（箱のネコ）', 'Chesed_Original': 'ケセド', 'Drone_Audio': 'ドローン', 'EN0001': 'プレナパテス（EN0001）', 'EN0003': 'ペロロジラ（色彩）', 'EN0004': 'プレナパテス（EN0004）', 'EN0005_Original': 'グレゴリオ', 'EN0006_Original': 'クロカゲ', 'EN0007_Original': 'ゲブラ（EN0007）', 'EN0008_Original_01': 'セトの憤怒', 'EN0009_Original': 'コクマー', 'EN0010_Original': 'ゲブラ（EN0010）', 'EN0011_Original_01': 'ティファレト', 'EN0013_Original': 'イェソド', 'EN0015_Original': 'マルクト', 'EN0020_Original': 'デカグラマトン', 'EN0021_Original': 'EN0021（名前不明）', 'EN0022_Original_01': 'ドラム缶ガニ', 'EN0022_Original_02': 'ドラム缶ガニ（その2）', 'EN0023_Core': '悪夢コア', 'EN0023_EkibenDrone': '駅弁ドローン', 'EN0023_Monkey_A1': 'サル（EN0023）', 'Goliath_Decagram_Vulcan': 'ゴリアテ', 'Goz_Original': 'ゴズ', 'GuardTower_Decagram_Grenade': 'ガードタワー', 'HOD_GuardTower_Cannon': 'ホドの砲台（キャノン）', 'HOD_GuardTower_Railgun': 'ホドの砲台（レールガン）', 'HOD_Original': 'ホド', 'HeavyTank_Audio': '重戦車', 'Hieronymus_Original': 'ヒエロニムス', 'KaitenFX_MK0': 'KAITEN_FX_Mk.0', 'Kether_Decagram_Cannon': 'ケテル（Type.C）', 'Kether_Decagram_EMP': 'ケテル（Type.E）', 'Kether_Decagram_Vulcan': 'ケテル（Type.V）', 'Kuro_Original': 'クロ', 'Labor_Decagram_Cannon': 'レイバー（キャノン）', 'Labor_Decagram_Guard': 'レイバー（防御型）', 'Perorozilla_Original': 'ペロロジラ', 'Shiro_Original': 'シロ', 'Wakamo_HoverCraft_Original': 'ワカモ（ホバークラフト）', 'Wakamo_Swimsuit_Original': 'ワカモ（水着・ボス）', '_MXCommon': '共通'}
OWN = {'binah', 'boxcat', 'chesed', 'drone', 'goliath', 'goz', 'guardtower', 'hod', 'heavytank', 'hieronymus', 'kaitenfx', 'kether', 'kuro', 'perorozilla', 'shiro'}
# ---- 言葉（長い組み合わせを先に使う）
T = {}
for l in open(os.path.join(D, 'words.txt'), encoding='utf-8').read().splitlines():
    if '=' in l:
        a, b = l.split('=', 1); assert a not in T or T[a] == b, l; T[a] = b
ML = max(len(k.split()) for k in T); left = collections.Counter(); lex = {}
RX = re.compile(r'(?:CH|Ch|EN|NP|ch|np)\d+|[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+\.\d+|\d+|[^\W_a-zA-Z0-9]+')
def tok(s):
    out = []                                   # (語, 前とくっついているか)
    for p in re.split(r'[_\s,&]+', s):
        for i, t in enumerate(re.findall(RX, p)): out.append((t, i > 0))
    return out
def tr(stem, drop, bg):
    s = stem
    for a, b in (('CharacterGrowth', 'Character_Growth'), ('ShirokoRidingSuit', 'Shiroko'), ('HoshinoSwimsuit', 'SSHoshino'), ('MutsukiNewyear', 'Mutsuki_Newyear'), ('Serika Newyear', 'Serika_Newyear'), ('SSHoshino', 'hoshinoswimsuit'), ('WakamoSS', 'wakamoswimsuit'), ('SSIzuna', 'izunaswimsuit'), ('SSChise', 'chiseswimsuit'), ('Mutsuki_NY', 'mutsukinewyear'), ('GuardTower', 'guardtower'), ('HeavyTank', 'heavytank'), ('KaitenFX', 'kaitenfx'), ('BoxCat', 'boxcat'), ('MiniGame', 'Minigame'), ('PopUp', 'Popup'), ('RPSControl', 'RpsControl'), ('LevelUp', 'Levelup'), ('LvUp', 'Levelup'), ('Lvup', 'Levelup'), ('QTE', 'Qte'), ('MomoTalk', 'Momotalk'), ('AroPla', 'Aropla'), ('SMG_', 'SMG_')): s = s.replace(a, b)
    s = s.replace('kaitenfx_MK0', 'kaitenfx')
    if 'ui' in drop and not bg: s = s.replace('UI_Notice', 'UI_Tsuchi')
    t = tok(s); t = [x for x in t if x[0].lower() not in ('sfx',)]
    t = [x for i, x in enumerate(t) if not (x[0].lower() in drop)]
    out = []; i = 0
    while i < len(t):
        for n in range(min(ML, len(t) - i), 0, -1):
            k = ' '.join(x[0].lower() for x in t[i:i + n])
            if k in T: w = T[k]; break
        else:
            n = 1; k = t[i][0].lower(); w = None
        g = t[i][1]; pv = t[i - 1][0] if i else ''
        if w is None:
            if k.isdigit(): w = k
            elif len(k) == 1:
                w = t[i][0]
                if k == 'l' and (bg or pv.lower() in ('moving', 'move')): w = 'ループ'
                elif k in 'lr' and pv.lower() in ('run', 'bracelet'): w = '左' if k == 'l' else '右'
                elif k in 'sml' and pv.lower() == 'explosion': w = {'s': '小', 'm': '中', 'l': '大'}[k]
            elif k in SWIM: w = SWIM[k]
            elif k in who and (re.match(r'(ch|np)\d', k) or k in first): w = who[k]
            else: w = t[i][0]; left[k] += 1; lex.setdefault(k, stem)
        if w: out.append((w, g))
        i += n
    s = ''
    for w, g in out: s += w if (g and s) or not s else '_' + w
    return s
SWIM = {'hoshinoswimsuit': '小鳥遊ホシノ（水着）', 'wakamoswimsuit': '狐坂ワカモ（水着）', 'izunaswimsuit': '久田イズナ（水着）', 'chiseswimsuit': '和楽チセ（水着）', 'mutsukinewyear': '浅黄ムツキ（正月）'}
def name(rel):
    """rel: 英語名のファイル（例 Audio\\SFX_UI\\UI_Notice.wav）→ (フォルダ, 日本語の名前)"""
    f = rel.split('\\')[-1]
    p = rel.split('\\'); stem = f[:-4]; drop = set(); pre = ''; bg = False
    if p[0] == 'Audio':
        out = {'SFX_BackGroundEffect': '環境音', 'SFX_Common': '戦闘共通', 'SFX_Common_Buff': '戦闘共通', 'SFX_ScenarioEffect': 'ストーリー', 'SFX_UI': '画面操作'}.get(p[1], 'その他')
        if p[1] == 'SFX_UI' and p[2:3] == ['SFX_Gacha']: out = 'ガチャ'; drop = {'gacha', 'ui'}; pre = 'ガチャ'
        drop = drop or {'環境音': {'ui', 'bg', 'fx', 'sound'}, 'ストーリー': {'se'}, '画面操作': {'ui'}, '戦闘共通': {'common'}, 'その他': {'none'}}[out]; bg = out == '環境音'
    elif p[0] == 'Cafe': out = 'カフェ'
    elif p[0] == 'MiniGame': out = 'ミニゲーム'; pre = 'リズム'; drop = {'mini'}
    elif p[0] == 'ProdResources': out = 'カットシーン'; drop = {'audio'}
    elif p[0] == 'SpineLobbies': out = 'メモリアルロビー'; drop = {'spine', 'lobby'}
    elif p[0] == 'Characters':
        if p[1] == '_MXCommon':
            out = '生徒・フィールド共通'
            if stem.startswith('SFX_FX_Level') or 'Obstacles' in stem or 'Audio_Common_Characters' not in rel and False: out = '生徒・フィールド共通'
        else:
            k = p[1].replace('_Original', '').lower(); sc = '_scenario' in k; k = re.sub(r'_scenario.*', '', k)
            pre = who.get(k) or who.get(re.sub(r'_0\d$', '', k)) or p[1].replace('_Original', '')
            drop = {x for x, n in who.items() if n == pre} | ({'ch100'} if k == 'ch0100' else set())
            if sc: pre += '_ストーリー用'
            out = '生徒\\' + pre.replace('_ストーリー用', ''); drop |= set(re.split('_', k)) | {'original', 'skill', 'scenario', 'ridingsuit', 'swimsuit' if 'swimsuit' in k else k, 'hoshinoswimsuit'}
    else:
        pre = NPC.get(p[1]) or p[1].replace('_Original', '') + '（名前不明）'; out = '敵・ボス\\' + pre; drop = {p[1].split('_')[0].lower(), 'original'} & (OWN | {x for x in [p[1].split('_')[0].lower()] if x.startswith('en0')}) | {'original', 'decagram'}
        if p[1].startswith('EN0023'): drop |= {'EN0023_Core': {'core'}, 'EN0023_EkibenDrone': {'ekiben', 'drone'}, 'EN0023_Monkey_A1': {'monkey'}}.get(p[1], set())
        if p[1].startswith('Labor'): drop |= {'labor', 'guard'}
        if p[1] == 'EN0006_Original': drop.add('en00006')
        if p[1] == 'KaitenFX_MK0': drop |= {'kaitenger', 'mk'}
        if p[1].startswith('Wakamo_S'): drop |= {'wakamo', 'ch0175'}
        if p[1] == '_MXCommon': pre = ''; drop = {'common'}
    w = tr(stem, drop, bg); n = '_'.join(x for x in (pre, w) if x) or stem
    return out, re.sub(r'[\\/:*?"<>|]', '_', n)
