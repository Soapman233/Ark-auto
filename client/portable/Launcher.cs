// C# 5, built with the Windows inbox compiler. No system installation,
// downloader or command interpreter is needed to open the WPF client.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

[assembly: AssemblyTitle("卫戍助手")]
[assembly: AssemblyProduct("卫戍助手")]
[assembly: AssemblyDescription("卫戍助手 · 便携版")]

internal static class Launcher
{
    static readonly Assembly Self = Assembly.GetExecutingAssembly();

    static string Digest(Stream data)
    {
        using (var sha = SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(data)).Replace("-", "");
    }

    static bool QuickCheck(string name)
    {
        return name.StartsWith("tools/", StringComparison.Ordinal) ||
               name.StartsWith("client/data/", StringComparison.Ordinal) ||
               name == "ArkAuto.exe" || name == "ArkAuto.dll" || name == "hostfxr.dll" ||
               name == ".runtime/ark-full/ArkHarness/config.yaml" ||
               name == ".runtime/ark-full/ArkHarness/runtime/python.exe" ||
               name == ".runtime/ark-full/ArkHarness/runtime/node.exe" ||
               name.StartsWith(".runtime/ark-full/ArkHarness/models/alpha-ark/", StringComparison.Ordinal) ||
               name.StartsWith(".runtime/ark-full/ArkHarness/engines/alpha040/", StringComparison.Ordinal);
    }

    static bool Valid(string path, bool full)
    {
        if (!File.Exists(Path.Combine(path, "ArkAuto.exe"))) return false;
        using (var checks = new StreamReader(Self.GetManifestResourceStream("checksums")))
        {
            checks.ReadLine();
            string line;
            while ((line = checks.ReadLine()) != null)
            {
                string name = line.Substring(65);
                if (!full && !QuickCheck(name)) continue;
                string file = Path.Combine(path, name);
                if (!File.Exists(file)) return false;
                using (var input = File.OpenRead(file))
                    if (Digest(input) != line.Substring(0, 64)) return false;
            }
        }
        return true;
    }

    static void Unpack(string path, string digest, bool full)
    {
        // Publish only verified trees. A failed upgrade leaves the old tree,
        // including its settings, run logs and stop markers, intact.
        string suffix = Guid.NewGuid().ToString("N").Substring(0, 8);
        string stage = Path.Combine(Path.GetDirectoryName(path), "new-" + suffix);
        if (Directory.Exists(stage)) throw new IOException("解包目录已存在，请重试。");
        using (var payload = Self.GetManifestResourceStream("client.zip"))
        {
            if (Digest(payload) != digest) throw new InvalidDataException("文件校验失败，请重新复制完整的 EXE。");
            payload.Position = 0;
            using (var zip = new ZipArchive(payload, ZipArchiveMode.Read))
                zip.ExtractToDirectory(stage);
        }
        if (!Valid(stage, full)) throw new InvalidDataException("客户端解包不完整，请检查磁盘空间并重试。");
        if (Directory.Exists(path)) Directory.Move(path, path + ".old-" + suffix);
        Directory.Move(stage, path);
    }

    static void Prepare(string path, string digest)
    {
        Application.EnableVisualStyles();
        using (var dialog = new Form {
            Text = "卫戍助手", StartPosition = FormStartPosition.CenterScreen,
            FormBorderStyle = FormBorderStyle.FixedDialog, ControlBox = false,
            ClientSize = new Size(336, 94), BackColor = Color.White,
            Font = new Font("Microsoft YaHei UI", 10), AutoScaleMode = AutoScaleMode.Dpi
        })
        {
            dialog.Controls.Add(new Label {
                Text = "正在准备本地引擎，请稍候…", AutoSize = true, Location = new Point(20, 18)
            });
            dialog.Controls.Add(new ProgressBar {
                Style = ProgressBarStyle.Marquee, Bounds = new Rectangle(22, 55, 292, 9)
            });
            Exception error = null;
            dialog.Shown += async delegate {
                try { await Task.Run(() => Unpack(path, digest, false)); }
                catch (Exception e) { error = e; }
                finally { dialog.Close(); }
            };
            Application.Run(dialog);
            if (error != null) throw error;
        }
    }

    [STAThread]
    public static int Main(string[] args)
    {
        // --extract-only <test cache> never launches the client or shows UI.
        bool test = args.Length == 2 && args[0] == "--extract-only";
        if (!test && args.Length != 0) return 2;
        try
        {
            string root = test ? Path.GetFullPath(args[1]) : Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "ArkAuto", "packs");
            string digest;
            using (var checks = new StreamReader(Self.GetManifestResourceStream("checksums")))
                digest = checks.ReadLine();
            string id = digest.Substring(0, 16);
            string path = Path.Combine(root, id);
            using (var gate = new Mutex(false, @"Local\ArkAuto-Pack-" + id))
            {
                try { gate.WaitOne(); }
                catch (AbandonedMutexException) { /* Prior preparation was interrupted. */ }
                try
                {
                    if (!Valid(path, test))
                    {
                        if (test) Unpack(path, digest, true);
                        else Prepare(path, digest);
                    }
                    if (!test)
                        Process.Start(new ProcessStartInfo(Path.Combine(path, "ArkAuto.exe")) {
                            UseShellExecute = false, WorkingDirectory = path
                        });
                }
                finally { gate.ReleaseMutex(); }
            }
            return 0;
        }
        catch (Exception error)
        {
            if (test) Console.Error.WriteLine(error);
            else MessageBox.Show(error.GetBaseException().Message, "卫戍助手", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
