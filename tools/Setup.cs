using System;
using System.IO;
using System.IO.Compression;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Text;
using System.Runtime.InteropServices;
using System.Reflection;
using System.Windows.Forms;
using System.Diagnostics;
using System.Threading.Tasks;
using System.Collections.Generic;

class Setup : Form
{
    static readonly string[] Files = {
        "_internal", "flat", "Licenses", "Engines/ModelCover.exe",
        "rounded.ico", "version.txt", "Lethargia.exe"
    };
    static string DefaultPath = Path.Combine(Environment.GetFolderPath(
        Environment.SpecialFolder.LocalApplicationData), "Lethargia");
    readonly TextBox location = new TextBox();
    readonly Label message = new Label();
    readonly Button install, browse;
    readonly PrivateFontCollection fonts = new PrivateFontCollection();
    readonly Bitmap portrait;
    float scale;
    readonly Label folderLabel = new Label();
    readonly Button exit;
    readonly Control scroll = new Control();
    int dragOffset;
    bool working;

    [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] static extern bool ReleaseCapture();
    [DllImport("user32.dll")] static extern IntPtr SendMessage(IntPtr hwnd, int msg, IntPtr wp, IntPtr lp);

    int Px(int units) { return (int)Math.Round(units * scale); }
    Rectangle Box(int x, int y, int w, int h)
    {
        return new Rectangle(Px(x), Px(y), Px(w), Px(h));
    }

    static GraphicsPath Rounded(Rectangle box, int radius)
    {
        var path = new GraphicsPath();
        int d = radius * 2;
        path.AddArc(box.Left, box.Top, d, d, 180, 90);
        path.AddArc(box.Right-d, box.Top, d, d, 270, 90);
        path.AddArc(box.Right-d, box.Bottom-d, d, d, 0, 90);
        path.AddArc(box.Left, box.Bottom-d, d, d, 90, 90);
        path.CloseFigure();
        return path;
    }

    void PaintButton(object sender, PaintEventArgs e)
    {
        var b = (Button)sender;
        bool hover = b.Enabled && b.ClientRectangle.Contains(b.PointToClient(Cursor.Position));
        bool primary = b == install;
        var g = e.Graphics;
        g.SmoothingMode = SmoothingMode.AntiAlias;
        g.Clear(b == exit ? Opaque(0x1d2221) : BackColor);
        var box = Rectangle.Inflate(b.ClientRectangle, -1, -1);
        using (var shape = Rounded(box, Px(6))) {
            if (b == exit) {
                if (hover) using (var red = new SolidBrush(Opaque(0xaf3941))) g.FillPath(red, shape);
                int c = b.Width/2, a = Px(5);
                using (var pen = new Pen(ForeColor, Math.Max(1f, 1.4f*scale))) {
                    g.DrawLine(pen,c-a,c-a,c+a,c+a);
                    g.DrawLine(pen,c-a,c+a,c+a,c-a);
                }
                return;
            }
            int bg = primary ? (hover ? 0x33394c : 0x252a38) : (hover ? 0x33353a : 0x202124);
            int line = primary ? (hover ? 0x617097 : 0x3f465d) : (hover ? 0x494b52 : 0x353639);
            using (var brush = new SolidBrush(Opaque(bg))) g.FillPath(brush, shape);
            using (var pen = new Pen(Opaque(b.Focused ? 0x79869f : line))) g.DrawPath(pen, shape);
        }
        g.TextRenderingHint = TextRenderingHint.ClearTypeGridFit;
        using (var ink = new SolidBrush(Opaque(!b.Enabled ? 0x9396a4 : primary ? 0xdae2ff : 0xe8e8ec)))
        using (var format = new StringFormat { Alignment=StringAlignment.Center, LineAlignment=StringAlignment.Center })
            g.DrawString(b.Text, b.Font, ink, b.ClientRectangle, format);
    }

    static Color Opaque(int rgb)
    {
        return Color.FromArgb(255, Color.FromArgb(rgb));
    }

    Button Action(string caption, int x, int y, int width)
    {
        var b = new Button { Text=caption, Bounds=Box(x,y,width,36),
            FlatStyle=FlatStyle.Flat, Cursor=Cursors.Hand, TabStop=caption.Length>0 };
        b.FlatAppearance.BorderSize = 0;
        b.Paint += PaintButton;
        b.MouseEnter += delegate { b.Invalidate(); };
        b.MouseLeave += delegate { b.Invalidate(); };
        Controls.Add(b);
        return b;
    }

    Setup()
    {
        Text = "Lethargia";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        using (var screen = Graphics.FromHwnd(IntPtr.Zero)) scale = screen.DpiX / 96f;
        var assembly = Assembly.GetExecutingAssembly();
        using (var stream = assembly.GetManifestResourceStream("portrait.png"))
        using (var image = Image.FromStream(stream)) portrait = new Bitmap(image);
        using (var stream = assembly.GetManifestResourceStream("Nunito.ttf"))
        using (var reader = new BinaryReader(stream)) {
            byte[] data = reader.ReadBytes((int)stream.Length);
            var handle = GCHandle.Alloc(data, GCHandleType.Pinned);
            try { fonts.AddMemoryFont(handle.AddrOfPinnedObject(),data.Length); }
            finally { handle.Free(); }
        }
        BackColor = Opaque(0x151618);
        ForeColor = Opaque(0xe8e8ec);
        FormBorderStyle = FormBorderStyle.None;
        DoubleBuffered = true;
        MaximizeBox = MinimizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        AutoScaleMode = AutoScaleMode.None;
        ClientSize = new Size(Px(508),Px(204));
        exit = Action("",468,4,36);
        exit.AccessibleName = "Close";
        exit.Click += delegate { Close(); };
        folderLabel.Text = "Installation folder";
        folderLabel.UseCompatibleTextRendering = true;
        Controls.Add(folderLabel);
        location.BorderStyle = BorderStyle.None;
        location.Multiline = true;
        location.WordWrap = false;
        location.AcceptsReturn = false;
        location.BackColor = Opaque(0x202124);
        location.ForeColor = ForeColor;
        location.Text = DefaultPath;
        location.TextChanged += FitPathHeight;
        location.TextChanged += delegate { ShowAction(); };
        location.GotFocus += delegate { Invalidate(); };
        location.LostFocus += delegate { Invalidate(); };
        Controls.Add(location);
        scroll.BackColor = location.BackColor;
        scroll.Cursor = Cursors.Hand;
        scroll.Paint += PaintScroll;
        scroll.MouseDown += BeginScroll;
        scroll.MouseMove += DragScroll;
        scroll.MouseEnter += delegate { scroll.Invalidate(); };
        scroll.MouseLeave += delegate { scroll.Invalidate(); };
        Controls.Add(scroll);
        location.KeyUp += delegate { scroll.Invalidate(); };
        location.MouseMove += delegate { scroll.Invalidate(); };
        location.MouseUp += delegate { scroll.Invalidate(); };
        browse = Action("Browse",375,88,113);
        browse.Click += delegate {
            using (var dialog = new FolderBrowserDialog()) {
                dialog.SelectedPath = Directory.Exists(location.Text) ? location.Text : Path.GetDirectoryName(DefaultPath);
                if (dialog.ShowDialog(this) == DialogResult.OK)
                    location.Text = dialog.SelectedPath;
            }
        };
        message.TextAlign = ContentAlignment.MiddleLeft;
        message.UseCompatibleTextRendering = true;
        message.ForeColor = Opaque(0xb5b7c1);
        Controls.Add(message);
        install = Action("Install",328,144,160);
        ShowAction();
        LayoutForScale(scale);
        AcceptButton = install;
        ActiveControl = install;
        install.Click += async delegate {
            string folder = location.Text.Trim();
            bool upgrade = IsInstallation(folder);
            if (upgrade && MessageBox.Show(this,
                "Update Lethargia in " + folder + "?\nYour settings and libraries will be kept. Exit Lethargia from the tray first.",
                Text, MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return;
            working = true;
            install.Enabled = browse.Enabled = location.Enabled = false;
            message.Text = "Installing…";
            try {
                await Task.Run(() => Deploy(folder, null, upgrade));
                Start(folder);
                working = false;
                Close();
            } catch (Exception ex) {
                working = false;
                install.Enabled = browse.Enabled = location.Enabled = true;
                message.Text = "Installation failed.";
                MessageBox.Show(this, ex.Message, Text);
            }
        };
    }

    static bool IsInstallation(string folder)
    {
        try {
            return File.Exists(Path.Combine(folder,"Lethargia.exe")) &&
                   File.Exists(Path.Combine(folder,"version.txt"));
        } catch (ArgumentException) { return false; }
    }

    void ShowAction()
    {
        install.Text = IsInstallation(location.Text.Trim()) ? "Update" : "Install";
    }

    void LayoutForScale(float factor)
    {
        SuspendLayout();
        scale = factor;
        ClientSize = new Size(Px(508),Px(204));
        using (var frame = Rounded(ClientRectangle,Px(8))) Region = new Region(frame);
        Font = new Font(fonts.Families[0],13*scale,FontStyle.Regular,GraphicsUnit.Pixel);
        exit.Bounds = Box(468,4,36,36);
        folderLabel.Bounds = Box(20,60,460,24);
        location.Font = new Font("Segoe UI",13*scale,FontStyle.Regular,GraphicsUnit.Pixel);
        location.Bounds = Box(32,94,321,24);
        scroll.Bounds = Box(32,115,321,8);
        browse.Bounds = Box(375,88,113,36);
        message.Bounds = Box(20,144,295,36);
        install.Bounds = Box(328,144,160,36);
        install.Font = new Font(Font.FontFamily,14*scale,FontStyle.Bold,GraphicsUnit.Pixel);
        FitPathHeight(location,EventArgs.Empty);
        ResumeLayout(false);
        Invalidate(true);
    }

    protected override void WndProc(ref Message m)
    {
        base.WndProc(ref m);
        if (m.Msg == 0x02E0 && install != null) {
            // WM_DPICHANGED supplies the destination monitor's DPI and origin.
            var origin = (Point)Marshal.PtrToStructure(m.LParam,typeof(Point));
            LayoutForScale((m.WParam.ToInt64() & 0xffff) / 96f);
            Location = origin;
        }
    }

    Rectangle PathBox { get { return Box(20,88,345,36); } }

    void FitPathHeight(object sender, EventArgs e)
    {
        int width = TextRenderer.MeasureText(location.Text, location.Font, Size.Empty,
            TextFormatFlags.SingleLine | TextFormatFlags.NoPrefix).Width;
        bool overflow = width > location.Width;
        scroll.Visible = overflow;
        location.Height = location.Font.Height + Px(3);
        location.Top = PathBox.Top + (PathBox.Height - location.Height - (overflow ? Px(8) : 0))/2;
    }

    int FirstVisible()
    {
        return location.GetCharIndexFromPosition(Point.Empty);
    }

    int LastStart()
    {
        int end = location.GetCharIndexFromPosition(new Point(location.Width-1,0));
        return Math.Max(1,location.TextLength - (end - FirstVisible() + 1));
    }

    Rectangle Thumb()
    {
        int length = Math.Max(1,location.TextLength);
        int max = LastStart();
        int width = Math.Max(Px(24),scroll.Width * (length-max) / length);
        int x = (scroll.Width-width) * Math.Min(max,FirstVisible()) / max;
        return new Rectangle(x,0,width,scroll.Height);
    }

    void PaintScroll(object sender, PaintEventArgs e)
    {
        var g = e.Graphics;
        g.SmoothingMode = SmoothingMode.AntiAlias;
        var thumb = Thumb();
        int y = scroll.Height/2;
        bool hover = scroll.Capture || scroll.ClientRectangle.Contains(scroll.PointToClient(Cursor.Position));
        using (var track = new Pen(Opaque(0x303136),Px(2)))
            g.DrawLine(track,0,y,scroll.Width,y);
        using (var pen = new Pen(Opaque(hover ? 0x98a6c5 : 0x65738e),Px(3))) {
            pen.StartCap = pen.EndCap = LineCap.Round;
            g.DrawLine(pen,thumb.Left+Px(2),y,thumb.Right-Px(2),y);
        }
    }

    void BeginScroll(object sender, MouseEventArgs e)
    {
        if (e.Button != MouseButtons.Left) return;
        var thumb = Thumb();
        dragOffset = thumb.Contains(e.Location) ? e.X - thumb.Left : thumb.Width/2;
        scroll.Capture = true;
        DragScroll(sender,e);
    }

    void DragScroll(object sender, MouseEventArgs e)
    {
        if (!scroll.Capture || e.Button != MouseButtons.Left) return;
        int travel = scroll.Width - Thumb().Width;
        int x = Math.Max(0,Math.Min(travel,e.X-dragOffset));
        int target = (int)Math.Round((double)x * LastStart()/travel);
        // EM_LINESCROLL moves the view without changing the selection.
        SendMessage(location.Handle,0xB6,new IntPtr(target-FirstVisible()),IntPtr.Zero);
        scroll.Invalidate();
    }

    protected override void OnMouseDown(MouseEventArgs e)
    {
        if (e.Button == MouseButtons.Left && e.Y < Px(44)) {
            ReleaseCapture();
            SendMessage(Handle,0xA1,new IntPtr(2),IntPtr.Zero);
        } else if (PathBox.Contains(e.Location)) location.Focus();
        base.OnMouseDown(e);
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        var g = e.Graphics;
        g.SmoothingMode = SmoothingMode.AntiAlias;
        g.InterpolationMode = InterpolationMode.HighQualityBicubic;
        g.TextRenderingHint = TextRenderingHint.ClearTypeGridFit;
        using (var head = new SolidBrush(Opaque(0x1d2221))) g.FillRectangle(head,Box(0,0,508,44));
        using (var halo = new GraphicsPath()) {
            halo.AddEllipse(Box(-55,-57,158,158));
            using (var glow = new PathGradientBrush(halo)) {
                glow.CenterColor = Color.FromArgb(103,254,113,49);
                glow.SurroundColors = new[]{Color.FromArgb(0,254,113,49)};
                g.FillRectangle(glow,Box(0,0,105,44));
            }
        }
        using (var clip = Rounded(Box(10,8,28,28),Px(7))) {
            g.SetClip(clip);
            g.DrawImage(portrait,Box(10,8,28,28));
            g.ResetClip();
        }
        using (var ink = new SolidBrush(ForeColor))
        using (var caption = new Font(Font.FontFamily,15*scale,FontStyle.Bold,GraphicsUnit.Pixel))
        using (var format = new StringFormat { LineAlignment=StringAlignment.Center })
            g.DrawString("Install Lethargia",caption,ink,Box(47,0,390,44),format);
        using (var separator = new Pen(Opaque(0x515454))) g.DrawLine(separator,0,Px(44),Width,Px(44));
        using (var outline = new Pen(Opaque(0x414346)))
        using (var frame = Rounded(Rectangle.Inflate(ClientRectangle,-1,-1),Px(8))) g.DrawPath(outline,frame);
        using (var field = Rounded(PathBox,Px(6)))
        using (var fill = new SolidBrush(location.BackColor))
        using (var stroke = new Pen(Opaque(location.Focused ? 0x79869f : 0x303136))) {
            g.FillPath(fill,field);
            g.DrawPath(stroke,field);
        }
    }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        if (working) e.Cancel = true;
        base.OnFormClosing(e);
    }

    static void CheckPath(string path)
    {
        for (var dir = new DirectoryInfo(path); dir != null; dir = dir.Parent)
            if (dir.Exists && (dir.Attributes & FileAttributes.ReparsePoint) != 0)
                throw new IOException("Choose a local folder without links.");
    }

    static void Extract(string stage)
    {
        using (var file = File.OpenRead(Application.ExecutablePath))
        using (var reader = new BinaryReader(file)) {
            file.Seek(-16,SeekOrigin.End);
            long count = reader.ReadInt64();
            if (reader.ReadInt64() != 0x31425548444F4D || count < 1 || count > file.Length - 16 || count > 900L*1024*1024)
                throw new InvalidDataException();
            file.Seek(-16-count,SeekOrigin.End);
            using (var payload = new MemoryStream(reader.ReadBytes((int)count)))
            using (var zip = new ZipArchive(payload,ZipArchiveMode.Read)) {
                foreach (var entry in zip.Entries) {
                    var path = Path.GetFullPath(Path.Combine(stage,entry.FullName));
                    if (!path.StartsWith(stage + "\\", StringComparison.OrdinalIgnoreCase) || entry.FullName.Contains(":"))
                        throw new InvalidDataException();
                    Directory.CreateDirectory(Path.GetDirectoryName(path));
                    entry.ExtractToFile(path);
                }
            }
        }
        foreach (var name in Files)
            if (!File.Exists(Path.Combine(stage,name)) && !Directory.Exists(Path.Combine(stage,name)))
                throw new InvalidDataException(name);
    }

    static void MoveItem(string source, string destination)
    {
        if (Directory.Exists(source)) Directory.Move(source,destination);
        else File.Move(source,destination);
    }

    static void Deploy(string folder, string expected, bool upgrade)
    {
        if (folder.Length < 4 || folder[1] != ':' || folder[2] != '\\')
            throw new IOException("Choose an absolute folder path.");
        var root = Path.GetFullPath(folder).TrimEnd('\\');
        CheckPath(root);
        Directory.CreateDirectory(root);
        using (var guard = new FileStream(Path.Combine(root,".setup.lock"), FileMode.CreateNew,
                   FileAccess.Write, FileShare.None, 1, FileOptions.DeleteOnClose)) {
            if (upgrade) {
                foreach (var name in Files) {
                    var path = Path.Combine(root,name);
                    if ((!File.Exists(path) && !Directory.Exists(path)) ||
                        (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                        throw new IOException("Incomplete Lethargia installation: " + name);
                }
                foreach (var process in Process.GetProcessesByName("Lethargia"))
                    using (process)
                        if (String.Equals(process.MainModule.FileName,Path.Combine(root,"Lethargia.exe"),StringComparison.OrdinalIgnoreCase))
                            throw new IOException("Exit Lethargia from the tray first.");
            } else if (Directory.GetFileSystemEntries(root).Length != 1)
                throw new IOException("Choose an empty folder or an existing Lethargia installation.");
            ReplaceFiles(root,expected,upgrade);
        }
    }

    static Version PackageVersion(string text)
    {
        var version = new Version(text);
        if (version.Build < 0) throw new InvalidDataException();
        return version.Revision < 0
            ? new Version(version.Major, version.Minor, version.Build, 0)
            : version;
    }

    static void ReplaceFiles(string root, string expected, bool upgrade)
    {
        var stage = Path.Combine(root,".setup-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(stage);
        var saved = Path.Combine(stage,"previous");
        var old = new List<string>();
        var replaced = new List<string>();
        try {
            Extract(stage);
            string channelFile = Path.Combine("_internal","channel.txt");
            string channel = File.ReadAllText(Path.Combine(stage,channelFile)).Trim();
            if (channel != "Stable" && channel != "Alpha") throw new InvalidDataException(channelFile);
            if (upgrade) {
                string previous = Path.Combine(root,channelFile);
                // Installations predating channels have no channelFile.
                // Only a confirmed manual update may switch an Alpha installation to Stable.
                if (expected != null && File.Exists(previous) && File.ReadAllText(previous).Trim() != "Stable")
                    throw new IOException("Use the installer manually to switch to Stable.");
                if (expected != null && channel != "Stable")
                    throw new IOException("Public updates require a Stable package.");
                var installed = PackageVersion(File.ReadAllText(Path.Combine(root,"version.txt")).Trim());
                var next = PackageVersion(File.ReadAllText(Path.Combine(stage,"version.txt")).Trim());
                if (expected != null && next != PackageVersion(expected)) throw new InvalidDataException();
                if (next <= installed)
                    throw new IOException("Installed version " + installed + " is already up to date.");
            }
            CheckPath(Path.Combine(root,"Engines"));
            Directory.CreateDirectory(Path.Combine(root,"Engines"));
            Directory.CreateDirectory(Path.Combine(saved,"Engines"));
            foreach (var name in Files) {
                var target = Path.Combine(root,name);
                if (File.Exists(target) || Directory.Exists(target)) {
                    if (!upgrade || (File.GetAttributes(target) & FileAttributes.ReparsePoint) != 0)
                        throw new IOException(target);
                    MoveItem(target,Path.Combine(saved,name));
                    old.Add(name);
                }
                MoveItem(Path.Combine(stage,name),target);
                replaced.Add(name);
            }
            // Only the in-app updater supplies an expected version. Keep the
            // letter pending across an interrupted restart, outside managed files.
            if (expected != null && !File.Exists(Path.Combine(root,"future-notice.read"))) {
                const string marker = "future-notice.pending";
                string pending = Path.Combine(root,marker);
                if (!File.Exists(pending)) {
                    File.WriteAllText(Path.Combine(stage,marker),"");
                    MoveItem(Path.Combine(stage,marker),pending);
                    replaced.Add(marker);
                }
            }
            if (old.Count > 0) {
                var backups = Path.Combine(root,"backups");
                CheckPath(backups);
                Directory.CreateDirectory(backups);
                Directory.Move(saved, Path.Combine(backups,"hub-"+Guid.NewGuid().ToString("N")));
            }
        } catch {
            replaced.Reverse();
            foreach (var name in replaced) MoveItem(Path.Combine(root,name),Path.Combine(stage,name));
            old.Reverse();
            foreach (var name in old) MoveItem(Path.Combine(saved,name),Path.Combine(root,name));
            // Only the private extraction directory remains after a successful rollback.
            Directory.Delete(stage,true);
            throw;
        }
        Directory.Delete(Path.Combine(stage,"Engines"));
        if (old.Count == 0) {
            Directory.Delete(Path.Combine(saved,"Engines"));
            Directory.Delete(saved);
        }
        Directory.Delete(stage);
    }

    static void Start(string folder)
    {
        Process.Start(new ProcessStartInfo(Path.Combine(folder,"Lethargia.exe")) {
            WorkingDirectory=folder, UseShellExecute=false });
    }

    [STAThread]
    static int Main(string[] args)
    {
        try {
            if (!SetProcessDpiAwarenessContext(new IntPtr(-4))) SetProcessDPIAware();
        } catch (EntryPointNotFoundException) { SetProcessDPIAware(); }
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        try {
            if (args.Length == 0) Application.Run(new Setup());
            else if (args.Length == 4 && args[0] == "--update") {
                var root = Path.GetFullPath(args[1]);
                using (var parent = Process.GetProcessById(int.Parse(args[2]))) {
                    if (!String.Equals(parent.MainModule.FileName,Path.Combine(root,"Lethargia.exe"),StringComparison.OrdinalIgnoreCase))
                        throw new InvalidDataException();
                    using (var signal = System.Threading.EventWaitHandle.OpenExisting("LethargiaUpdate-" + parent.Id))
                        signal.Set();
                    if (!parent.WaitForExit(30000))
                        throw new IOException("Close Lethargia first.");
                }
                Deploy(root,args[3],true);
                Start(root);
            } else if (args.Length == 2 && args[0] == "--check-install") Deploy(args[1],null,false);
            else return 2;
            return 0;
        } catch (Exception ex) {
            if (args.Length == 0 || args[0] != "--check-install") MessageBox.Show(ex.Message,"Lethargia");
            return 1;
        }
    }
}
