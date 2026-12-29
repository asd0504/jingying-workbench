// 净影工作台 Windows 安装器（C# 5 / .NET Framework 4.x）
// - 自身末尾追加 7z 载荷（最后 16 字节：8 字节载荷长度 + 8 字节魔数 "JYPAYLD1"）
// - 内嵌 7za.exe，仅安装程序本体（不含模型权重；模型由应用内按需下载）
// - 默认装到 %LOCALAPPDATA%\Programs\JingYing，空间不足时自动选择剩余空间最大的就绪磁盘 X:\Programs\JingYing
// - 支持 /S --silent /D=目录 --dir=目录 --no-launch --no-shortcut --no-reg
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

namespace JingYingInstaller
{
    // InstallerInfo（Version / RequiredBytes）由 scripts\build_installer.ps1 在构建时生成并一同编译。
    internal static class InstallerCore
    {
        private static readonly string LogPath = Path.Combine(Path.GetTempPath(), "JingYingInstall.log");

        public static void Log(string message)
        {
            try
            {
                File.AppendAllText(LogPath, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + " " + message + Environment.NewLine, Encoding.UTF8);
            }
            catch { }
        }

        public static string DefaultTargetDir()
        {
            long need = InstallerInfo.RequiredBytes + 300L * 1024 * 1024;
            string local = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "JingYing");
            try
            {
                string localRoot = Path.GetPathRoot(local);
                DriveInfo localDrive = new DriveInfo(localRoot);
                if (localDrive.AvailableFreeSpace >= need) return local;
            }
            catch { }

            DriveInfo best = null;
            foreach (DriveInfo d in DriveInfo.GetDrives())
            {
                try
                {
                    if (!d.IsReady || d.DriveType != DriveType.Fixed) continue;
                    if (d.AvailableFreeSpace < need) continue;
                    if (best == null || d.AvailableFreeSpace > best.AvailableFreeSpace) best = d;
                }
                catch { }
            }
            if (best != null)
                return Path.Combine(best.Name, "Programs", "JingYing");
            throw new InvalidOperationException(
                "没有找到剩余空间足够的磁盘（安装需要约 " + FormatGb(InstallerInfo.RequiredBytes) + "，另需约 300MB 余量）。请清理磁盘后重试。");
        }

        private static string FormatGb(long bytes)
        {
            return (bytes / 1024.0 / 1024.0 / 1024.0).ToString("0.00") + " GB";
        }

        private static string ExtractEmbedded7za(string workDir)
        {
            string path = Path.Combine(workDir, "7za.exe");
            Assembly asm = Assembly.GetExecutingAssembly();
            using (Stream s = asm.GetManifestResourceStream("SevenZip.7za.exe"))
            {
                if (s == null) throw new InvalidOperationException("安装器缺少内嵌解压组件");
                using (FileStream fs = new FileStream(path, FileMode.Create, FileAccess.Write))
                {
                    byte[] buf = new byte[65536];
                    int n;
                    while ((n = s.Read(buf, 0, buf.Length)) > 0) fs.Write(buf, 0, n);
                }
            }
            return path;
        }

        private static string ExtractPayload(string workDir)
        {
            string exe = Assembly.GetExecutingAssembly().Location;
            string payload = Path.Combine(workDir, "payload.7z");
            using (FileStream fs = new FileStream(exe, FileMode.Open, FileAccess.Read, FileShare.Read))
            {
                if (fs.Length < 64) throw new InvalidDataException("安装器文件不完整");
                byte[] footer = new byte[16];
                fs.Seek(-16, SeekOrigin.End);
                ReadExact(fs, footer, 16);
                string magic = Encoding.ASCII.GetString(footer, 8, 8);
                if (magic != "JYPAYLD1") throw new InvalidDataException("安装器未包含有效载荷");
                long size = BitConverter.ToInt64(footer, 0);
                long offset = fs.Length - 16 - size;
                if (size <= 0 || offset < 0) throw new InvalidDataException("安装器载荷长度无效");
                fs.Seek(offset, SeekOrigin.Begin);
                using (FileStream fo = new FileStream(payload, FileMode.Create, FileAccess.Write))
                {
                    byte[] buf = new byte[4 * 1024 * 1024];
                    long left = size;
                    while (left > 0)
                    {
                        int want = (int)Math.Min(buf.Length, left);
                        int n = fs.Read(buf, 0, want);
                        if (n <= 0) throw new EndOfStreamException("安装器载荷不完整");
                        fo.Write(buf, 0, n);
                        left -= n;
                    }
                }
            }
            return payload;
        }

        private static void ReadExact(Stream s, byte[] buf, int count)
        {
            int got = 0;
            while (got < count)
            {
                int n = s.Read(buf, got, count - got);
                if (n <= 0) throw new EndOfStreamException();
                got += n;
            }
        }

        private static void Run7za(string sevenZa, string payload, string target, Action<string> report)
        {
            ProcessStartInfo psi = new ProcessStartInfo();
            psi.FileName = sevenZa;
            psi.Arguments = "x \"" + payload + "\" -o\"" + target + "\" -y -bsp1 -bso1 -bse1";
            psi.UseShellExecute = false;
            psi.CreateNoWindow = true;
            psi.RedirectStandardOutput = true;
            psi.RedirectStandardError = true;
            using (Process p = new Process())
            {
                p.StartInfo = psi;
                p.OutputDataReceived += delegate(object sender, DataReceivedEventArgs e)
                {
                    if (e.Data != null && report != null) report("正在解压程序文件… " + e.Data.Trim());
                };
                p.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e)
                {
                    if (e.Data != null) Log("7za stderr: " + e.Data);
                };
                p.Start();
                p.BeginOutputReadLine();
                p.BeginErrorReadLine();
                p.WaitForExit();
                if (p.ExitCode != 0)
                    throw new InvalidOperationException("解压程序文件失败（7za exit=" + p.ExitCode + "），请确认目标目录可写且磁盘空间充足。");
            }
        }

        private static void CreateShortcut(string lnkPath, string targetExe, string workDir)
        {
            Type shellType = Type.GetTypeFromProgID("WScript.Shell");
            if (shellType == null) return;
            dynamic shell = Activator.CreateInstance(shellType);
            dynamic sc = shell.CreateShortcut(lnkPath);
            sc.TargetPath = targetExe;
            sc.WorkingDirectory = workDir;
            sc.IconLocation = targetExe + ",0";
            sc.Description = "净影工作台";
            sc.Save();
        }

        private static void WriteUninstaller(string target, string version)
        {
            string ps = "$ErrorActionPreference='SilentlyContinue'\r\n" +
                "$dir = Split-Path -Parent $MyInvocation.MyCommand.Path\r\n" +
                "Remove-Item -LiteralPath 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\JingYing' -Recurse -Force\r\n" +
                "Remove-Item -LiteralPath (Join-Path ([Environment]::GetFolderPath('Desktop')) '净影工作台.lnk') -Force\r\n" +
                "Remove-Item -LiteralPath (Join-Path ([Environment]::GetFolderPath('Programs')) '净影工作台.lnk') -Force\r\n" +
                "Set-Location $env:TEMP\r\n" +
                "$cmd = \"Start-Sleep -Seconds 2; Remove-Item -LiteralPath '\" + $dir.Replace(\"'\", \"''\") + \"' -Recurse -Force\"\r\n" +
                "Start-Process -WindowStyle Hidden -FilePath 'powershell.exe' -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-Command',$cmd)\r\n";
            string psPath = Path.Combine(target, "uninstall.ps1");
            File.WriteAllText(psPath, ps, new UTF8Encoding(true));
            string cmd = "@echo off\r\npowershell.exe -NoProfile -ExecutionPolicy Bypass -File \"%~dp0uninstall.ps1\"\r\n";
            File.WriteAllText(Path.Combine(target, "uninstall.cmd"), cmd, Encoding.Default);

            string regPath = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\JingYing";
            using (RegistryKey key = Registry.CurrentUser.CreateSubKey(regPath))
            {
                if (key != null)
                {
                    key.SetValue("DisplayName", "净影工作台");
                    key.SetValue("DisplayVersion", version);
                    key.SetValue("Publisher", "JingYing");
                    key.SetValue("InstallLocation", target);
                    string exe = Path.Combine(target, "JingYing.exe");
                    key.SetValue("DisplayIcon", exe + ",0");
                    key.SetValue("UninstallString",
                        "powershell.exe -NoProfile -ExecutionPolicy Bypass -File \"" + psPath + "\"");
                    key.SetValue("QuietUninstallString",
                        "powershell.exe -NoProfile -ExecutionPolicy Bypass -File \"" + psPath + "\"");
                    key.SetValue("NoModify", 1, RegistryValueKind.DWord);
                    key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
                    key.SetValue("EstimatedSize", (int)(InstallerInfo.RequiredBytes / 1024), RegistryValueKind.DWord);
                }
            }
        }

        public static string Install(string target, bool noShortcut, bool noReg, Action<string> report)
        {
            if (string.IsNullOrWhiteSpace(target)) throw new ArgumentException("安装目录不能为空");
            target = Path.GetFullPath(target.Trim());
            Log("开始安装 v" + InstallerInfo.Version + " 到 " + target);

            string root = Path.GetPathRoot(target);
            if (string.IsNullOrEmpty(root)) throw new ArgumentException("安装目录无效：" + target);
            DriveInfo drive = new DriveInfo(root);
            if (!drive.IsReady) throw new InvalidOperationException("目标磁盘不可用：" + root);
            if (drive.AvailableFreeSpace < InstallerInfo.RequiredBytes + 100L * 1024 * 1024)
                throw new InvalidOperationException(
                    "目标磁盘剩余空间不足（可用 " + FormatGb(drive.AvailableFreeSpace) +
                    "，需要约 " + FormatGb(InstallerInfo.RequiredBytes + 100L * 1024 * 1024) + "）。");

            Directory.CreateDirectory(target);
            string workDir = Path.Combine(Path.GetDirectoryName(target), ".jingying_install_" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(workDir);
            try
            {
                if (report != null) report("正在准备安装组件…");
                string sevenZa = ExtractEmbedded7za(workDir);
                string payload = ExtractPayload(workDir);
                if (report != null) report("正在解压程序文件（约 " + FormatGb(InstallerInfo.RequiredBytes) + "）…");
                Run7za(sevenZa, payload, target, report);

                string exe = Path.Combine(target, "JingYing.exe");
                if (!File.Exists(exe)) throw new InvalidOperationException("安装完成但未找到 JingYing.exe，请查看日志：" + LogPath);

                if (!noShortcut)
                {
                    try
                    {
                        CreateShortcut(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "净影工作台.lnk"), exe, target);
                        CreateShortcut(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "净影工作台.lnk"), exe, target);
                    }
                    catch (Exception ex) { Log("创建快捷方式失败（忽略）：" + ex.Message); }
                }
                WriteUninstaller(target, InstallerInfo.Version);
                if (noReg)
                {
                    try
                    {
                        Registry.CurrentUser.DeleteSubKeyTree(@"Software\Microsoft\Windows\CurrentVersion\Uninstall\JingYing", false);
                    }
                    catch { }
                }
                Log("安装完成：" + target);
                return target;
            }
            finally
            {
                try { if (Directory.Exists(workDir)) Directory.Delete(workDir, true); } catch { }
            }
        }
    }

    internal sealed class InstallForm : Form
    {
        private readonly TextBox _dirBox;
        private readonly Button _browseBtn;
        private readonly Button _installBtn;
        private readonly ProgressBar _bar;
        private readonly Label _status;
        private readonly BackgroundWorker _worker;
        private bool _ok;

        public InstallForm(string defaultDir)
        {
            Text = "净影工作台 安装程序 v" + InstallerInfo.Version;
            StartPosition = FormStartPosition.CenterScreen;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            MinimizeBox = false;
            ClientSize = new Size(560, 230);
            BackColor = Color.FromArgb(248, 250, 252);
            try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }

            Label title = new Label();
            title.Text = "净影工作台 · 本地优先的图片/视频去水印与多模块桌面工作台";
            title.Font = new Font(SystemFonts.MessageBoxFont, FontStyle.Bold);
            title.AutoSize = false;
            title.SetBounds(18, 14, 524, 26);
            Controls.Add(title);

            Label tip = new Label();
            tip.Text = "安装包仅含程序本体，不包含模型权重；首次使用某个 AI 功能时，请在「设置与模型」页按需下载对应模型包。";
            tip.SetBounds(18, 44, 524, 34);
            Controls.Add(tip);

            Label dirLabel = new Label();
            dirLabel.Text = "安装目录：";
            dirLabel.SetBounds(18, 90, 70, 22);
            Controls.Add(dirLabel);

            _dirBox = new TextBox();
            _dirBox.Text = defaultDir;
            _dirBox.SetBounds(90, 88, 366, 24);
            Controls.Add(_dirBox);

            _browseBtn = new Button();
            _browseBtn.Text = "浏览…";
            _browseBtn.SetBounds(464, 86, 74, 28);
            _browseBtn.Click += delegate
            {
                using (FolderBrowserDialog dlg = new FolderBrowserDialog())
                {
                    dlg.Description = "选择净影工作台安装目录";
                    dlg.SelectedPath = _dirBox.Text;
                    if (dlg.ShowDialog(this) == DialogResult.OK) _dirBox.Text = dlg.SelectedPath;
                }
            };
            Controls.Add(_browseBtn);

            _bar = new ProgressBar();
            _bar.SetBounds(18, 128, 520, 18);
            _bar.Style = ProgressBarStyle.Marquee;
            _bar.Visible = false;
            Controls.Add(_bar);

            _status = new Label();
            _status.Text = "点击「安装」开始。安装不会自动下载模型。";
            _status.SetBounds(18, 152, 520, 40);
            Controls.Add(_status);

            _installBtn = new Button();
            _installBtn.Text = "安装";
            _installBtn.SetBounds(438, 194, 100, 28);
            _installBtn.Click += delegate { StartInstall(); };
            Controls.Add(_installBtn);

            Button cancelBtn = new Button();
            cancelBtn.Text = "退出";
            cancelBtn.SetBounds(350, 194, 80, 28);
            cancelBtn.Click += delegate { Close(); };
            Controls.Add(cancelBtn);

            _worker = new BackgroundWorker();
            _worker.WorkerReportsProgress = true;
            _worker.DoWork += delegate(object sender, DoWorkEventArgs e)
            {
                string[] opts = (string[])e.Argument;
                string msg = "安装完成。";
                try
                {
                    InstallerCore.Install(opts[0], opts[1] == "1", false, delegate(string m)
                    {
                        _worker.ReportProgress(0, m);
                        Thread.Sleep(15);
                    });
                }
                catch (Exception ex)
                {
                    e.Result = ex;
                    return;
                }
                e.Result = msg;
            };
            _worker.ProgressChanged += delegate(object sender, ProgressChangedEventArgs e)
            {
                _status.Text = Convert.ToString(e.UserState);
            };
            _worker.RunWorkerCompleted += delegate(object sender, RunWorkerCompletedEventArgs e)
            {
                _bar.Visible = false;
                _browseBtn.Enabled = true;
                _dirBox.Enabled = true;
                if (e.Result is Exception)
                {
                    Exception ex = (Exception)e.Result;
                    _installBtn.Enabled = true;
                    _status.Text = "安装失败：" + ex.Message;
                    MessageBox.Show(this, "安装失败：\n" + ex.Message + "\n\n日志：" + Path.Combine(Path.GetTempPath(), "JingYingInstall.log"), "净影工作台", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    return;
                }
                _ok = true;
                _status.Text = "安装完成，正在启动净影工作台…";
                _installBtn.Enabled = false;
                string target = _dirBox.Text.Trim();
                try
                {
                    ProcessStartInfo psi = new ProcessStartInfo(Path.Combine(target, "JingYing.exe"));
                    psi.WorkingDirectory = target;
                    psi.UseShellExecute = true;
                    Process.Start(psi);
                }
                catch (Exception ex) { MessageBox.Show(this, "启动失败，请手动双击桌面快捷方式：\n" + ex.Message); }
                Close();
            };
        }

        private void StartInstall()
        {
            string dir = _dirBox.Text.Trim();
            if (dir.Length == 0)
            {
                MessageBox.Show(this, "请填写安装目录。");
                return;
            }
            _installBtn.Enabled = false;
            _browseBtn.Enabled = false;
            _dirBox.Enabled = false;
            _bar.Visible = true;
            _status.Text = "正在安装，请稍候…";
            _worker.RunWorkerAsync(new string[] { dir, "0" });
        }
    }

    internal static class Program
    {
        [STAThread]
        private static int Main(string[] args)
        {
            bool silent = false;
            bool noLaunch = false;
            bool noShortcut = false;
            bool noReg = false;
            string dir = "";
            foreach (string a in args)
            {
                string low = a.ToLowerInvariant();
                if (low == "/s" || low == "--silent") silent = true;
                else if (low == "--no-launch") noLaunch = true;
                else if (low == "--no-shortcut") noShortcut = true;
                else if (low == "--no-reg") noReg = true;
                else if (a.StartsWith("/D=", StringComparison.OrdinalIgnoreCase)) dir = a.Substring(3).Trim('"');
                else if (low.StartsWith("--dir=")) dir = a.Substring(6).Trim('"');
            }
            try
            {
                if (dir.Length == 0) dir = InstallerCore.DefaultTargetDir();
                if (silent)
                {
                    InstallerCore.Install(dir, noShortcut, noReg, null);
                    if (!noLaunch)
                    {
                        string exe = Path.Combine(dir, "JingYing.exe");
                        if (File.Exists(exe))
                        {
                            try
                            {
                                ProcessStartInfo psi = new ProcessStartInfo(exe);
                                psi.WorkingDirectory = dir;
                                psi.UseShellExecute = false;
                                Process.Start(psi);
                            }
                            catch { }
                        }
                    }
                    return 0;
                }
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new InstallForm(dir));
                return 0;
            }
            catch (Exception ex)
            {
                InstallerCore.Log("安装失败：" + ex);
                if (!silent)
                {
                    try
                    {
                        MessageBox.Show("安装失败：\n" + ex.Message + "\n\n日志：" + Path.Combine(Path.GetTempPath(), "JingYingInstall.log"),
                            "净影工作台", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    }
                    catch { }
                }
                return 1;
            }
        }
    }
}