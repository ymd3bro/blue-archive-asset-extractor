// ブルアカ素材抽出.exe の画面。何が増えたかを main.py に聞いて並べ、選んだものだけを main.py に取り出させる。
// はじめて開いたときは、動かすのに必要な部品をダウンロードして（部品.tsv）、ゲームと素材の場所を決める（設定.json）。
// 作り直すとき: exeを作り直す.bat
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("ブルアカ素材抽出")]
[assembly: AssemblyProduct("ブルアカ素材抽出")]
[assembly: AssemblyVersion("1.1.0.0")]
[assembly: AssemblyFileVersion("1.1.0.0")]

class Tree : TreeView {                                   // チェックを速く 2 回押すと表示がずれる不具合をさける
    protected override void WndProc(ref Message m) { if (m.Msg == 0x203) m.Msg = 0x201; base.WndProc(ref m); }
}

class Item { public string Kind, Id, State, Label; public double Mb; }

class Main_ : Form {
    static readonly string[] Kinds = { "立ち絵", "メモロビ", "背景", "ミニスチル", "音楽", "効果音", "ボイス", "3Dモデル", "ステージ", "カフェ家具", "障害物" };
    static readonly string[] Notes = { "と表情差分", "（メモリアルロビーの止まった絵）", "", "", "", "", "（タイトル・バトル・カフェなど）", "（生徒・敵）", "（3D）", "（3D）", "（3D）" };
    const int RootMax = 114;                              // main.py の LONGEST と合わせる（259 - 145）
    readonly string dir = AppDomain.CurrentDomain.BaseDirectory, extra, keep, rootArg = "";
    readonly Tree tree = new Tree(); readonly TextBox log = new TextBox(); readonly Label head = new Label(), foot = new Label(); readonly ProgressBar bar = new ProgressBar();
    readonly Button all = B("全部選ぶ"), none = B("全部外す"), again = B("もう一度調べる"), folder = B("素材のフォルダを開く"), result = B("前の結果を見る"), place = B("場所の設定"), go = B("取り出す"), stop = B("中止");
    readonly List<Item> items = new List<Item>(); Process proc; bool busy, inner; volatile bool stopped; string mode = ""; double total, got;

    static Button B(string s) { return new Button { Text = s, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Padding = new Padding(10, 4, 10, 4), Margin = new Padding(0, 0, 8, 0), FlatStyle = FlatStyle.System }; }

    Main_(string[] args) {
        extra = string.Join(" ", args.Select(a => "\"" + a + "\"")); int i = Array.IndexOf(args, "--state"); keep = i >= 0 && i + 1 < args.Length ? args[i + 1] : Path.Combine(dir, "記録"); i = Array.IndexOf(args, "--root"); if (i >= 0 && i + 1 < args.Length) rootArg = args[i + 1];
        Text = "ブルアカ素材抽出 " + Assembly.GetExecutingAssembly().GetName().Version.ToString(3); Font = new Font("Yu Gothic UI", 10.5f); AutoScaleMode = AutoScaleMode.Dpi; ClientSize = new Size(820, 820); MinimumSize = new Size(640, 560); StartPosition = FormStartPosition.CenterScreen;
        try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
        var t = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 7, Padding = new Padding(16) };
        t.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        foreach (var r in new[] { new RowStyle(SizeType.AutoSize), new RowStyle(SizeType.Percent, 62), new RowStyle(SizeType.AutoSize), new RowStyle(SizeType.Percent, 38), new RowStyle(SizeType.Absolute, 14), new RowStyle(SizeType.AutoSize), new RowStyle(SizeType.AutoSize) }) t.RowStyles.Add(r);
        head.AutoSize = true; head.Font = new Font(Font.FontFamily, 13f, FontStyle.Bold); head.Margin = new Padding(0, 0, 0, 10);
        tree.Dock = DockStyle.Fill; tree.CheckBoxes = true; tree.ShowLines = false; tree.FullRowSelect = true; tree.HideSelection = true; tree.ItemHeight = 28; tree.Margin = new Padding(0); tree.AfterCheck += Checked; tree.AccessibleName = "取り出すもの";
        log.Dock = DockStyle.Fill; log.Multiline = true; log.ReadOnly = true; log.ScrollBars = ScrollBars.Vertical; log.BackColor = Color.White; log.Margin = new Padding(0); log.AccessibleName = "ようす"; log.MaxLength = 0;
        bar.Dock = DockStyle.Fill; bar.Margin = new Padding(0, 4, 0, 4); bar.MarqueeAnimationSpeed = 30; foot.AutoSize = true; foot.ForeColor = Color.DimGray; foot.Margin = new Padding(0, 8, 0, 0);
        foot.Text = "中身が変わったものは、昔のファイルに上書きします。選ばなかったものは、次に開いたときもここに出ます。";
        t.Controls.Add(head); t.Controls.Add(tree); t.Controls.Add(Row(all, none, again)); t.Controls.Add(log); t.Controls.Add(bar); t.Controls.Add(Row(go, stop, folder, result, place)); t.Controls.Add(foot); Controls.Add(t);
        go.Font = new Font(Font, FontStyle.Bold);
        all.Click += delegate { SetAll(true); }; none.Click += delegate { SetAll(false); }; again.Click += delegate { Look(); };
        go.Click += delegate { if (mode == "準備") Prepare(); else if (mode == "場所") Place(); else Take(); };
        stop.Click += delegate { Stop(); }; folder.Click += delegate { OpenRoot(); }; result.Click += delegate { OpenResult(); }; place.Click += delegate { Place(); };
        Shown += delegate { Look(); };
        FormClosing += (s, e) => { if (busy && !Stop()) e.Cancel = true; };
    }
    static FlowLayoutPanel Row(params Control[] c) { var p = new FlowLayoutPanel { AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Dock = DockStyle.Fill, Margin = new Padding(0, 10, 0, 10) }; p.Controls.AddRange(c); return p; }

    // ---- main.py を動かす
    void Run(string args, Action<int> done) {
        string py = Path.Combine(PyDir, "python.exe"), main = Path.Combine(dir, @"プログラム\main.py");
        var p = new Process { StartInfo = Quiet(py, "-B -u -X utf8 \"" + main + "\" " + args + " " + extra) }; stopped = false; Busy(true); proc = p; Listen(p);
        try { p.Start(); } catch (Exception e) { Say("始められませんでした: " + e.Message); proc = null; Busy(false); head.Text = "始められませんでした（下を見てください）"; go.Enabled = false; return; }
        p.BeginOutputReadLine(); p.BeginErrorReadLine();
        ThreadPool.QueueUserWorkItem(delegate { p.WaitForExit(); int c = p.ExitCode; Ui(delegate { proc = null; Busy(false); done(c); }); });
    }
    ProcessStartInfo Quiet(string exe, string args) { return new ProcessStartInfo(exe, args) { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true, StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8, WorkingDirectory = dir }; }
    void Listen(Process p) {
        DataReceivedEventHandler h = (s, e) => { if (e.Data != null) Ui(delegate { if (e.Data.StartsWith("\t")) Tick(e.Data); else Say(e.Data); }); };
        p.OutputDataReceived += h; p.ErrorDataReceived += h;
    }
    void Tick(string l) {                                 // 進みぐあい（取り出した大きさの割合）
        var f = l.Split('\t'); double v; if (f.Length < 3 || total <= 0 || !double.TryParse(f[2], NumberStyles.Float, CultureInfo.InvariantCulture, out v)) return;
        got += v; int p = (int)Math.Min(100, 100 * got / total); bar.Style = ProgressBarStyle.Blocks; bar.Value = p; head.Text = "取り出しています…（" + p + "%）";
    }
    void Ui(Action a) { try { if (!IsDisposed && IsHandleCreated) BeginInvoke(a); } catch (InvalidOperationException) { } }
    void Say(string s) { log.AppendText(s + "\r\n"); }
    void Busy(bool b) { busy = b; bar.Value = 0; tree.Enabled = all.Enabled = none.Enabled = again.Enabled = go.Enabled = place.Enabled = !b; stop.Enabled = b; bar.Style = b ? ProgressBarStyle.Marquee : ProgressBarStyle.Blocks; }
    bool Stop() {
        if (!busy) return true;
        string q = mode == "準備" ? "準備を途中でやめますか？\n次に開いたときに、もう一度始められます。" : "取り出しを途中でやめますか？\nもう入ったファイルはそのまま残ります。残りは、次に動かしたときに取り出せます。";
        if (MessageBox.Show(this, q, Text, MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return false;
        if (!busy) return true;
        stopped = true; var p = proc;
        if (p != null) try { Process.Start(new ProcessStartInfo("taskkill", "/PID " + p.Id + " /T /F") { UseShellExecute = false, CreateNoWindow = true }).WaitForExit(10000); } catch { }      // ここで始めたものだけを止める
        return true;
    }

    // ---- 調べる
    string ListFile { get { return Path.Combine(keep, "_一覧.txt"); } }
    string OffFile { get { return Path.Combine(keep, "選ばない種類.txt"); } }
    void Wait_(string m, string title, string button) { mode = m; head.Text = title; go.Text = button; go.Enabled = true; again.Enabled = all.Enabled = none.Enabled = stop.Enabled = false; place.Enabled = m == "場所"; tree.Nodes.Clear(); items.Clear(); log.Clear(); }
    void Look() {
        if (busy) return;
        if (!File.Exists(Path.Combine(dir, @"プログラム\main.py")) || !File.Exists(PartsFile)) {
            Wait_("", "「プログラム」フォルダが見つかりません", "取り出す"); go.Enabled = folder.Enabled = false;
            Say("zip の中から直接開いたときは、zip を右クリックして「すべて展開」してから、出てきたフォルダの中の exe を開いてください。"); Say("この exe は、いっしょに入っているフォルダと同じ場所に置いたまま使ってください。"); return;
        }
        if (!Prepared) {
            Wait_("準備", "はじめに、動かすのに必要な部品を入れます", "準備を始める");
            Say("約 40MB をダウンロードします（はじめの 1 回だけ）。インターネットにつないで、「準備を始める」を押してください。\r\n");
            Say("ダウンロード元: python.org（Python）、pypi.org（画像や音を読む部品）、unpkg.com（立ち絵とメモロビを描く Spine の部品）");
            Say("このフォルダの中だけに入れます。Windows の設定は変えません。いらなくなったら、フォルダごと消せば元どおりです。"); return;
        }
        if (extra == "" && (Setting("ゲームのフォルダ") == "" || Setting("素材のフォルダ") == "")) { Wait_("場所", "ゲームと、素材を入れるフォルダを決めてください", "場所を決める"); Place(); return; }
        SaveOff(); mode = ""; go.Text = "選んだものを取り出す"; head.Text = "ゲームのデータを調べています…"; log.Clear(); tree.Nodes.Clear(); items.Clear();
        try { Directory.CreateDirectory(keep); File.Delete(ListFile); } catch (Exception e) { Say("このフォルダには書きこめません。デスクトップやドキュメントなど、別の場所に動かしてください: " + e.Message); head.Text = "調べられませんでした（下を見てください）"; go.Enabled = false; return; }
        Run("--list \"" + ListFile + "\"", c => {
            if (c != 0 || !File.Exists(ListFile)) { head.Text = stopped ? "調べるのをやめました" : "調べられませんでした（下を見てください）"; go.Enabled = all.Enabled = none.Enabled = false; return; }
            foreach (var l in File.ReadAllLines(ListFile, Encoding.UTF8)) { var f = l.Split('\t'); if (f.Length == 5) items.Add(new Item { Kind = f[0], Id = f[1], State = f[2], Label = f[3], Mb = double.Parse(f[4], CultureInfo.InvariantCulture) }); }
            Fill();
        });
    }
    void Fill() {
        var off = new HashSet<string>(File.Exists(OffFile) ? File.ReadAllLines(OffFile, Encoding.UTF8) : new string[0]);
        inner = true; tree.BeginUpdate(); tree.Nodes.Clear();
        for (int i = 0; i < Kinds.Length; i++) {
            string k = Kinds[i]; var its = items.Where(x => x.Kind == k).ToList(); int a = its.Count(x => x.State == "増えた"), b = its.Count(x => x.State == "変わった"); string s;
            if (its.Count == 0) s = "なし"; else if (a + b == 0) s = "調べるファイル " + its.Count + " 個（何が入っているかは、取り出すと分かります）"; else s = string.Join("　", new[] { a > 0 ? "増えた " + a : null, b > 0 ? "変わった " + b : null }.Where(x => x != null));
            if (its.Count > 0) s += "　（約 " + Size_(its.Sum(x => x.Mb)) + "）";
            var n = new TreeNode(k + Notes[i] + "　―　" + s) { Name = k, Checked = !off.Contains(k) }; if (its.Count == 0) n.ForeColor = Color.Gray;
            if (a + b > 0) n.Nodes.AddRange(its.Select(x => new TreeNode(x.State + "　" + x.Label) { Tag = x, Checked = n.Checked, ForeColor = x.State == "変わった" ? Color.FromArgb(150, 80, 0) : Color.FromArgb(0, 90, 160) }).ToArray());
            tree.Nodes.Add(n); if (n.Nodes.Count > 0 && n.Nodes.Count <= 12) n.Expand();
        }
        tree.EndUpdate(); if (tree.Nodes.Count > 0) tree.Nodes[0].EnsureVisible(); inner = false; Count();
    }
    static string Size_(double mb) { return mb >= 1000 ? (mb / 1000).ToString("0.0") + "GB" : Math.Ceiling(mb) + "MB"; }
    void Checked(object o, TreeViewEventArgs e) {
        if (inner) return;
        inner = true;
        if (e.Node.Parent == null) foreach (TreeNode n in e.Node.Nodes) n.Checked = e.Node.Checked; else e.Node.Parent.Checked = e.Node.Parent.Nodes.Cast<TreeNode>().Any(n => n.Checked);
        inner = false; Count();
    }
    void SetAll(bool b) { inner = true; foreach (TreeNode n in tree.Nodes) { n.Checked = b; foreach (TreeNode m in n.Nodes) m.Checked = b; } inner = false; Count(); }
    List<Item> Picked() {
        var r = new List<Item>();
        foreach (TreeNode n in tree.Nodes) if (n.Nodes.Count > 0) r.AddRange(n.Nodes.Cast<TreeNode>().Where(m => m.Checked).Select(m => (Item)m.Tag)); else if (n.Checked) r.AddRange(items.Where(x => x.Kind == n.Name));
        return r;
    }
    void Count() {
        var p = Picked(); int n = p.Count; head.Text = items.Count == 0 ? "新しい素材はありません" : "取り出すものを選んでください（" + items.Count + " 件のうち " + n + " 件、約 " + Size_(p.Sum(x => x.Mb)) + "）";
        go.Text = n > 0 ? "選んだものを取り出す" : "名前の付け直しだけする";
    }
    void SaveOff() { if (tree.Nodes.Count == Kinds.Length) try { File.WriteAllLines(OffFile, tree.Nodes.Cast<TreeNode>().Where(n => !n.Checked).Select(n => n.Name).ToArray(), new UTF8Encoding(false)); } catch { } }

    // ---- 取り出す
    void Take() {
        SaveOff(); var p = Picked(); total = p.Sum(x => x.Mb); got = 0; string f = Path.Combine(keep, "_選んだもの.txt"); log.Clear();
        try { File.WriteAllLines(f, p.Select(x => x.Kind + "\t" + x.Id).ToArray(), new UTF8Encoding(false)); } catch (Exception e) { Say("書きこめませんでした: " + e.Message); return; }
        head.Text = p.Count > 0 ? "取り出しています…（" + p.Count + " 件）" : "名前を付け直しています…";
        Run("--pick \"" + f + "\"", c => {
            string m = stopped ? "途中でやめました" : c == 0 ? "終わりました" : c == 2 ? "終わりましたが、うまくいかなかったものがあります（下を見てください）" : "取り出せませんでした（下を見てください）";
            head.Text = m; if (stopped) Say("途中でやめました。「もう一度調べる」で、残りがまた出ます。"); if (c == 0 || c == 2) { tree.Nodes.Clear(); items.Clear(); go.Enabled = all.Enabled = none.Enabled = false; }
            else if (stopped) go.Enabled = false;
        });
    }
    void OpenRoot() {
        string r = rootArg != "" ? rootArg : Setting("素材のフォルダ");
        if (r == "" || !Directory.Exists(r)) Say("素材のフォルダは、まだありません。"); else Process.Start("explorer.exe", "\"" + r + "\"");
    }
    void OpenResult() {
        var f = Directory.Exists(keep) ? Directory.GetFiles(keep, "結果_*.txt").OrderBy(x => x, StringComparer.Ordinal).LastOrDefault() : null;
        if (f == null) Say("まだ結果はありません。"); else Process.Start(f);
    }

    // ---- はじめの準備: 部品.tsv の部品をダウンロードし、中身を確かめてから入れる
    string PyDir { get { return Path.Combine(dir, @"プログラム\python"); } }
    string PartsFile { get { return Path.Combine(dir, @"プログラム\部品.tsv"); } }
    bool Prepared { get { try { return File.ReadAllText(Path.Combine(PyDir, "準備ずみ.txt")).Trim() == Sha(Parts()); } catch { return false; } } }
    string Parts() { return File.ReadAllText(PartsFile, Encoding.UTF8).Replace("\r", ""); }
    static string Hex(byte[] b) { return BitConverter.ToString(b).Replace("-", "").ToLowerInvariant(); }
    static string Sha(string s) { using (var h = SHA256.Create()) return Hex(h.ComputeHash(Encoding.UTF8.GetBytes(s))); }
    static string ShaFile(string p) { using (var h = SHA256.Create()) using (var f = File.OpenRead(p)) return Hex(h.ComputeHash(f)); }
    static string NameOf(string url) { return url.Substring(url.LastIndexOf('/') + 1); }
    void Prepare() {
        log.Clear(); if (PyDir.Length > 130) { Say("このツールのフォルダの場所が長すぎます。D:\\ブルアカ素材抽出 のような短い場所に動かしてから、もう一度ためしてください。"); return; }
        stopped = false; proc = null; Busy(true); head.Text = "準備しています…";
        ThreadPool.QueueUserWorkItem(delegate {
            string err = null; try { DoPrepare(); } catch (OperationCanceledException) { err = ""; } catch (Exception e) { err = e.Message; }
            Ui(delegate {
                proc = null; Busy(false); if (err == null) { Look(); return; }
                again.Enabled = all.Enabled = none.Enabled = place.Enabled = false; if (stopped || err == "") head.Text = "準備を途中でやめました"; else { head.Text = "準備できませんでした（下を見てください）"; Say(err); }
                Say("「準備を始める」で、もう一度ためせます。");
            });
        });
    }
    void Check() { if (stopped) throw new OperationCanceledException(); }
    void DoPrepare() {
        ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12; string tmp = Path.Combine(dir, @"プログラム\_準備中"), get = Path.Combine(tmp, "d"), py = Path.Combine(tmp, "python"), rest = Path.Combine(tmp, "p");
        try { Directory.CreateDirectory(get); } catch (UnauthorizedAccessException) { throw new Exception("このフォルダには書きこめません。デスクトップやドキュメントなど、別の場所に動かしてください: " + dir); }
        try { if (new DriveInfo(Path.GetPathRoot(Path.GetFullPath(dir))).AvailableFreeSpace < 500L << 20) throw new Exception("空き容量が足りません（500MB くらい必要です）。"); } catch (ArgumentException) { }
        string text = Parts(); var rows = text.Split('\n').Where(l => l != "").Select(l => l.Split('\t')).ToList(); double sum = rows.Sum(x => double.Parse(x[3])), sofar = 0;
        foreach (var x in rows) {
            Check(); string q = Path.Combine(get, NameOf(x[4])), n = x[0] + " " + x[1];
            if (!File.Exists(q) || ShaFile(q) != x[2]) { Ui(delegate { Say(n + " をダウンロードしています…"); }); Download(x.Skip(4).ToArray(), q, x[2], n, sofar, sum); }
            sofar += double.Parse(x[3]);
        }
        Check(); Ui(delegate { if (busy) bar.Style = ProgressBarStyle.Marquee; Say("部品を入れています…"); });
        if (Directory.Exists(py)) Directory.Delete(py, true); if (Directory.Exists(rest)) Directory.Delete(rest, true); Directory.CreateDirectory(rest);
        ZipFile.ExtractToDirectory(Path.Combine(get, NameOf(rows[0][4])), py);                      // 1 行目は Python
        File.WriteAllText(Directory.GetFiles(py, "python3*._pth")[0], Path.GetFileName(Directory.GetFiles(py, "python3*.zip")[0]) + "\r\n.\r\nLib\\site-packages\r\n", new UTF8Encoding(false));
        foreach (var x in rows.Skip(1)) File.Copy(Path.Combine(get, NameOf(x[4])), Path.Combine(rest, NameOf(x[4])));
        Check(); var p = new Process { StartInfo = Quiet(Path.Combine(py, "python.exe"), "-B -u -X utf8 \"" + Path.Combine(dir, @"プログラム\準備.py") + "\" \"" + rest + "\"") }; Listen(p);
        p.Start(); proc = p; p.BeginOutputReadLine(); p.BeginErrorReadLine(); p.WaitForExit(); Check(); if (p.ExitCode != 0) throw new Exception("部品を入れられませんでした（" + p.ExitCode + "）。ウイルス対策ソフトが止めていないか確かめてください。");
        File.WriteAllText(Path.Combine(py, "準備ずみ.txt"), Sha(text));
        for (int i = 0; ; i++) try { if (Directory.Exists(PyDir)) Directory.Delete(PyDir, true); Directory.Move(py, PyDir); break; } catch (Exception e) { if (i >= 20 || !(e is IOException || e is UnauthorizedAccessException)) throw; Thread.Sleep(500); }      // ウイルス対策ソフトが調べている間は動かせない
        try { Directory.Delete(tmp, true); } catch { }
    }
    void Download(string[] urls, string q, string sha, string name, double sofar, double sum) {
        string err = "";
        for (int i = 0; i < 3 * urls.Length; i++) {
            Check();
            try {
                var w = (HttpWebRequest)WebRequest.Create(urls[i % urls.Length]); w.UserAgent = "Mozilla/5.0"; w.Timeout = w.ReadWriteTimeout = 30000;
                using (var r = w.GetResponse()) using (var a = r.GetResponseStream()) using (var b = File.Create(q)) {
                    var buf = new byte[1 << 16]; int k, last = -1; double n = sofar;
                    while ((k = a.Read(buf, 0, buf.Length)) > 0) { Check(); b.Write(buf, 0, k); n += k; int pc = (int)Math.Min(100, 100 * n / sum); if (pc != last) { last = pc; Ui(delegate { if (busy) { bar.Style = ProgressBarStyle.Blocks; bar.Value = pc; } }); } }
                }
                if (ShaFile(q) == sha) return;
                err = "中身が正しくありませんでした";
            } catch (OperationCanceledException) { throw; } catch (Exception e) { err = e.Message; }
            try { File.Delete(q); } catch { }
            Thread.Sleep(1000);
        }
        throw new Exception(name + " をダウンロードできませんでした: " + err + "\r\nインターネットにつながっているか確かめてください。");
    }

    // ---- 場所の設定（設定.json）
    string SetFile { get { return Path.Combine(dir, "設定.json"); } }
    string Setting(string k) {
        try {
            var m = Regex.Match(File.ReadAllText(SetFile, Encoding.UTF8), "\"" + k + "\"\\s*:\\s*\"((?:[^\"\\\\]|\\\\.)*)\"");
            return m.Success ? Regex.Replace(m.Groups[1].Value, @"\\(u[0-9a-fA-F]{4}|.)", x => x.Length > 2 ? ((char)Convert.ToInt32(x.Value.Substring(2), 16)).ToString() : x.Value.Substring(1)) : "";
        } catch { return ""; }
    }
    void Save(string game, string root) {
        string extra_ = Setting("制作データのフォルダ"); Func<string, string> q = x => "\"" + x.Replace("\\", "\\\\") + "\"";
        File.WriteAllText(SetFile, "{\r\n  \"ゲームのフォルダ\": " + q(game) + ",\r\n  \"素材のフォルダ\": " + q(root) + (extra_ != "" ? ",\r\n  \"制作データのフォルダ\": " + q(extra_) : "") + "\r\n}\r\n", new UTF8Encoding(false));
    }
    static bool IsGame(string p) { try { return Directory.Exists(Path.Combine(p, @"BlueArchive_Data\StreamingAssets\AssetBundles")) && File.Exists(Path.Combine(p, @"BlueArchive_Data\StreamingAssets\MediaPatch\Catalog\MediaCatalog.bytes")); } catch { return false; } }
    static string FixGame(string p) {                     // 中のフォルダや、1 つ上のフォルダを選んだときも見つける
        try {
            for (string x = Path.GetFullPath(p.Trim().Trim('"')); x != null; x = Path.GetDirectoryName(x)) foreach (var y in new[] { x, Path.Combine(x, "BlueArchive_JP"), Path.Combine(x, @"YostarGames\BlueArchive_JP") }) if (IsGame(y)) return y;
        } catch { }
        return null;
    }
    static string FindGame() {
        foreach (var hive in new[] { RegistryHive.LocalMachine, RegistryHive.CurrentUser }) foreach (var view in new[] { RegistryView.Registry64, RegistryView.Registry32 }) try {
            using (var b = RegistryKey.OpenBaseKey(hive, view)) using (var k = b.OpenSubKey(@"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")) if (k != null) foreach (var n in k.GetSubKeyNames()) using (var e = k.OpenSubKey(n)) {
                if (e == null) continue;
                var m = Regex.Match(e.GetValue("UninstallString") + "|" + e.GetValue("DisplayIcon"), @"([A-Za-z]:\\[^""|]*?)\\?BlueArchive_JP", RegexOptions.IgnoreCase);
                if (m.Success) { var g = FixGame(m.Groups[1].Value + "\\"); if (g != null) return g; }
            }
        } catch { }
        foreach (var d in DriveInfo.GetDrives()) try { if (d.DriveType == DriveType.Fixed && d.IsReady) foreach (var x in new[] { "", "Program Files", "Program Files (x86)", "Games" }) foreach (var y in new[] { @"YostarGames\BlueArchive_JP", "BlueArchive_JP" }) { var g = Path.Combine(d.Name, x, y); if (IsGame(g)) return g; } } catch { }
        return "";
    }
    void Place() {
        if (busy) return;
        string g0 = Setting("ゲームのフォルダ"), r0 = Setting("素材のフォルダ"); if (!IsGame(g0)) { var f = FindGame(); if (f != "") g0 = f; }
        using (var d = new Form { Text = "場所の設定", Font = Font, AutoScaleMode = AutoScaleMode.Dpi, ClientSize = new Size(700, 270), FormBorderStyle = FormBorderStyle.FixedDialog, MaximizeBox = false, MinimizeBox = false, StartPosition = FormStartPosition.CenterParent, ShowInTaskbar = false }) {
            var t = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 7, Padding = new Padding(16) }; t.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100)); t.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            TextBox a = new TextBox { Dock = DockStyle.Fill, Text = g0, AccessibleName = "ゲームのフォルダ" }, b = new TextBox { Dock = DockStyle.Fill, Text = r0 != "" ? r0 : Path.Combine(dir, "BlueArchive_素材"), AccessibleName = "素材を入れるフォルダ" };
            Button ga = B("選ぶ"), gb = B("選ぶ"), ok = B("決定"), no = B("やめる"); var free = new Label { AutoSize = true, ForeColor = Color.DimGray, Margin = new Padding(0, 6, 0, 0) };
            Func<string, Label> L = x => new Label { Text = x, AutoSize = true, Margin = new Padding(0, 6, 0, 4) };
            Action show = delegate { try { free.Text = "空き容量 " + (new DriveInfo(Path.GetPathRoot(Path.GetFullPath(b.Text))).AvailableFreeSpace / 1e9).ToString("0") + "GB（全部取り出すと約 35GB。一部だけなら少なくて大丈夫です）"; } catch { free.Text = " "; } }; show(); b.TextChanged += delegate { show(); };
            t.Controls.Add(L("ゲームのフォルダ（日本版の BlueArchive_JP）" + (g0 == "" ? "　※自動では見つかりませんでした" : "")), 0, 0); t.Controls.Add(a, 0, 1); t.Controls.Add(ga, 1, 1); t.Controls.Add(L("素材を入れるフォルダ（なければ作ります）"), 0, 2); t.Controls.Add(b, 0, 3); t.Controls.Add(gb, 1, 3); t.Controls.Add(free, 0, 4); t.Controls.Add(Row(ok, no), 0, 5);
            d.Controls.Add(t); d.AcceptButton = ok; d.CancelButton = no; no.DialogResult = DialogResult.Cancel;
            Action<TextBox, string> pick = (x, m) => { using (var f = new FolderBrowserDialog { Description = m, SelectedPath = Directory.Exists(x.Text) ? x.Text : "" }) if (f.ShowDialog(d) == DialogResult.OK) x.Text = f.SelectedPath; };
            ga.Click += delegate { pick(a, "ゲームのフォルダ（BlueArchive_JP）を選んでください"); }; gb.Click += delegate { pick(b, "素材を入れるフォルダを選んでください"); };
            ok.Click += delegate {
                Action<string> bad = m => MessageBox.Show(d, m, d.Text, MessageBoxButtons.OK, MessageBoxIcon.Warning); string g = FixGame(a.Text), r = b.Text.Trim().Trim('"');
                if (g == null) { bad("このフォルダには、ゲームのデータがありません。\nBlueArchive_JP のフォルダを選んでください。\n\n日本版の PC 版だけに対応しています。ゲームのダウンロードは、先に終わらせておいてください。"); return; }
                try { r = Regex.IsMatch(r, @"^([A-Za-z]:\\|\\\\)") ? Path.GetFullPath(r).TrimEnd('\\') : ""; } catch { r = ""; }
                if (r.Length < 4) { bad("素材を入れるフォルダを選んでください。\nドライブそのものではなく、D:\\BlueArchive_素材 のようなフォルダにしてください。"); return; }
                if (r.Length > RootMax) { bad("素材を入れるフォルダの場所が長すぎます。\nD:\\BlueArchive_素材 のような短い場所にしてください。"); return; }
                if ((r + "\\").StartsWith(g + "\\", StringComparison.OrdinalIgnoreCase)) { bad("ゲームのフォルダの中には入れられません。別の場所を選んでください。"); return; }
                string st = Path.Combine(keep, "取り出し済み.json"), moved = "";
                if (r0 != "" && !string.Equals(r, r0.TrimEnd('\\'), StringComparison.OrdinalIgnoreCase) && File.Exists(st)) {
                    var c = MessageBox.Show(d, "素材のフォルダを変えます。\n\nはい: 新しいフォルダに、はじめから取り出します\nいいえ: 今までの素材を自分で動かしたので、続きから取り出します", d.Text, MessageBoxButtons.YesNoCancel, MessageBoxIcon.Question);
                    if (c == DialogResult.Cancel) return; if (c == DialogResult.Yes) moved = Path.Combine(keep, "取り出し済み_前の場所_" + DateTime.Now.ToString("yyyy-MM-dd_HHmmss") + ".json");
                }
                try { Directory.CreateDirectory(r); if (moved != "") File.Move(st, moved); Save(g, r); } catch (Exception e) { bad("保存できませんでした: " + e.Message); return; }
                d.DialogResult = DialogResult.OK;
            };
            if (d.ShowDialog(this) == DialogResult.OK) Look();
        }
    }

    [STAThread] static void Main(string[] args) { Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false); Application.Run(new Main_(args)); }
}
