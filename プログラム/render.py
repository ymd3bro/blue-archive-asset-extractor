"""立ち絵（Spine）を、画面に出さない Chrome / Edge で描いて PNG にする"""
import os, re, json, threading, subprocess, tempfile, time, shutil
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import unquote
HERE = os.path.dirname(os.path.abspath(__file__)); safe = lambda n: re.sub(r'[^\w.\- ()]', '_', n)

class NoBrowser(RuntimeError): pass
def browser():
    for r in (os.environ.get('ProgramFiles', ''), os.environ.get('ProgramFiles(x86)', ''), os.environ.get('LOCALAPPDATA', '')):
        p = os.path.join(r, r'Google\Chrome\Application\chrome.exe')
        if r and os.path.isfile(p): return p
    for r in (os.environ.get('ProgramFiles(x86)', ''), os.environ.get('ProgramFiles', '')):
        p = os.path.join(r, r'Microsoft\Edge\Application\msedge.exe')
        if r and os.path.isfile(p): return p
    raise NoBrowser('Chrome も Edge も見つかりません。Google Chrome を入れてから、もう一度ためしてください')

def draw(src, index, out, page, work, nw=4):
    """src: 元データのフォルダ / index: {組: [ファイル]} → {組: 結果}"""
    os.makedirs(out, exist_ok=True); jobs = []; res = {}
    for g, files in sorted(index.items()):
        for at in (f for f in files if '.atlas' in f):
            sk = [f for f in files if '.skel' in f and f.split('.skel')[0].lower() == at.split('.atlas')[0].lower()]
            if sk: jobs.append(dict(group=g, atlas=at, skel=sk[0])); break
        else: res[g] = {'group': g, 'error': '元データがそろっていません'}
    total = len(jobs); jobs.reverse(); lock = threading.Lock(); byes = threading.Semaphore(0); last = [time.time()]; started = threading.Event()
    if not total: return res
    class H(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'
        def log_message(self, *a): pass
        def send(self, b, t='application/octet-stream', code=200):
            self.send_response(code); self.send_header('Content-Type', t); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
        def do_GET(self):
            p = self.path.split('?')[0]
            if p == '/': return self.send(open(os.path.join(HERE, page), 'rb').read(), 'text/html')
            if p == '/spine.js': return self.send(open(os.path.join(HERE, 'python', 'spine-webgl.min.js'), 'rb').read(), 'text/javascript')
            q = [safe(unquote(x)) for x in p.split('/')[1:]]
            if len(q) == 3 and q[0] == 'data':
                f = os.path.join(src, q[1], q[2])
                if os.path.isfile(f): return self.send(open(f, 'rb').read())
            self.send(b'', code=404)
        def do_POST(self):
            last[0] = time.time(); started.set()
            body = self.rfile.read(int(self.headers.get('Content-Length') or 0)); p = self.path.split('/')[1:]
            if p[0] == 'next':
                with lock: j = jobs.pop() if jobs else None
                return self.send(json.dumps(j).encode(), 'application/json')
            if p[0] == 'img':
                d = os.path.join(out, safe(unquote(p[1]))); os.makedirs(d, exist_ok=True)
                open(os.path.join(d, safe(unquote(p[2])) + '.png'), 'wb').write(body)
            elif p[0] == 'result':
                r = json.loads(body)
                with lock: res[r['group']] = r
            elif p[0] == 'bye': byes.release()
            self.send(b'ok')
    class S(ThreadingHTTPServer):
        def handle_error(self, *a): pass                     # ブラウザーを閉じたときの切断は問題ない
    srv = S(('127.0.0.1', 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    exe = browser(); procs = []; tmps = []
    try:
        for i in range(min(nw, total)):
            tmp = tempfile.mkdtemp(prefix=f'browser{i}_', dir=work); tmps.append(tmp)
            procs.append(subprocess.Popen([exe, '--headless=new', *(['--edge-skip-compat-layer-relaunch'] if 'msedge' in exe else []), f'--user-data-dir={tmp}', '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--disable-sync',
                '--disable-background-networking', '--enable-unsafe-swiftshader', '--disable-background-timer-throttling', '--disable-renderer-backgrounding', f'http://127.0.0.1:{srv.server_port}/?w={i}'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        left = len(procs)
        t0 = time.time(); gone = None
        while not started.wait(1):
            if all(p.poll() is not None for p in procs): gone = gone or time.time()                 # すぐ終わってしまった（別のものに引きつぐことがあるので、少し待つ）
            if time.time() - t0 > 120 or (gone and time.time() - gone > 20): raise NoBrowser(f'立ち絵を描くためのブラウザー（{os.path.basename(exe)}）が始まりませんでした。' + ('Google Chrome を入れてから、もう一度ためしてください' if 'msedge' in exe else 'Google Chrome が開けるか確かめてください'))
        while left:
            if byes.acquire(timeout=5): left -= 1
            elif time.time() - last[0] > 120: break
    finally:
        for p in procs: subprocess.run(['taskkill', '/PID', str(p.pid), '/T', '/F'], capture_output=True)      # ここで始めたブラウザーだけを閉じる
        srv.shutdown(); srv.server_close()
        for t in tmps: shutil.rmtree(t, ignore_errors=True)
    for g in index: res.setdefault(g, {'group': g, 'error': '時間切れ'})
    return res
