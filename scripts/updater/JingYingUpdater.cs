// 净影工作台 Windows 应用内更新器（C# 5 / .NET Framework 4.x）。
// 主程序退出后把 staging\files 替换到安装目录；覆盖前备份，任一步失败全部回滚；
// 成功后写入 file_manifest.json，并可重新启动 JingYing.exe。
// 用法：JingYingUpdater.exe --source <staging\files> --target <安装目录> --manifest <staging\update.json>
//        --backup <备份目录> [--pid 1234] [--restart <JingYing.exe>] [--quiet]
using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;

namespace JingYingUpdater
{
    internal static class Program
    {
        private static string _logPath = Path.Combine(Path.GetTempPath(), "JingYingUpdate.log");

        private static void Log(string message)
        {
            try
            {
                File.AppendAllText(_logPath, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + " " + message + Environment.NewLine, Encoding.UTF8);
            }
            catch { }
        }

        private static Dictionary<string, string> ParseArgs(string[] args)
        {
            Dictionary<string, string> map = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            for (int i = 0; i < args.Length; i++)
            {
                string a = args[i];
                if (!a.StartsWith("--")) continue;
                string key = a.Substring(2);
                string val = "1";
                if (i + 1 < args.Length && !args[i + 1].StartsWith("--"))
                {
                    val = args[i + 1];
                    i++;
                }
                map[key] = val;
            }
            return map;
        }

        [STAThread]
        private static int Main(string[] args)
        {
            Dictionary<string, string> a = ParseArgs(args);
            bool quiet = a.ContainsKey("quiet");
            try
            {
                string source = Require(a, "source");
                string target = Require(a, "target");
                string manifest = Require(a, "manifest");
                string backup = a.ContainsKey("backup") ? a["backup"] : Path.Combine(Path.GetDirectoryName(source) ?? source, "backup_cs");
                string restart = a.ContainsKey("restart") ? a["restart"] : "";
                int pid = 0;
                if (a.ContainsKey("pid")) int.TryParse(a["pid"], out pid);
                Log("开始更新：source=" + source + " target=" + target + " pid=" + pid);

                if (pid > 0)
                {
                    WaitForExit(pid, 60000);
                    Thread.Sleep(800);
                }
                if (!Directory.Exists(source)) throw new DirectoryNotFoundException("staging 目录不存在：" + source);
                if (!File.Exists(manifest)) throw new FileNotFoundException("更新清单不存在", manifest);
                if (!Directory.Exists(target)) Directory.CreateDirectory(target);

                string json = File.ReadAllText(manifest, Encoding.UTF8);
                JavaScriptSerializer ser = new JavaScriptSerializer();
                ser.MaxJsonLength = int.MaxValue;
                Dictionary<string, object> data = ser.Deserialize<Dictionary<string, object>>(json);
                if (data == null || !data.ContainsKey("files")) throw new InvalidDataException("更新清单缺少 files");

                List<Dictionary<string, object>> files = new List<Dictionary<string, object>>();
                IEnumerable rawFiles = data["files"] as IEnumerable;
                if (rawFiles == null) throw new InvalidDataException("更新清单 files 格式错误");
                foreach (object item in rawFiles)
                {
                    Dictionary<string, object> d = item as Dictionary<string, object>;
                    if (d != null) files.Add(d);
                }
                List<string> deletes = new List<string>();
                if (data.ContainsKey("delete") && data["delete"] is IEnumerable)
                {
                    foreach (object item in (IEnumerable)data["delete"])
                    {
                        string rel = item as string;
                        if (!string.IsNullOrEmpty(rel)) deletes.Add(NormalizeRel(rel));
                    }
                }
                if (files.Count == 0) throw new InvalidDataException("更新清单没有文件");

                // 清单中的 changes 是实际下载的差异文件；缺省时（外部手工构造）按全部文件处理
                HashSet<string> only = null;
                if (data.ContainsKey("changes") && data["changes"] is IEnumerable)
                {
                    only = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                    foreach (object item in (IEnumerable)data["changes"])
                    {
                        string rel = item as string;
                        if (!string.IsNullOrEmpty(rel)) only.Add(NormalizeRel(rel));
                    }
                }
                List<Dictionary<string, object>> pending = new List<Dictionary<string, object>>();
                foreach (Dictionary<string, object> f in files)
                {
                    string rel = NormalizeRel(Convert.ToString(f["path"]));
                    if (only == null || only.Contains(rel)) pending.Add(f);
                }

                // 预检：待替换的 staging 文件齐全且大小一致
                foreach (Dictionary<string, object> f in pending)
                {
                    string rel = NormalizeRel(Convert.ToString(f["path"]));
                    string src = Path.Combine(source, rel.Replace('/', Path.DirectorySeparatorChar));
                    if (!File.Exists(src)) throw new FileNotFoundException("staging 缺少文件", src);
                    long expected = Convert.ToInt64(f["size"]);
                    if (new FileInfo(src).Length != expected)
                        throw new InvalidDataException("staging 文件大小不符：" + rel);
                }

                Directory.CreateDirectory(backup);
                List<KeyValuePair<string, string>> applied = new List<KeyValuePair<string, string>>(); // target -> backup(null)
                try
                {
                    foreach (Dictionary<string, object> f in pending)
                    {
                        string rel = NormalizeRel(Convert.ToString(f["path"]));
                        string src = Path.Combine(source, rel.Replace('/', Path.DirectorySeparatorChar));
                        string dest = Path.Combine(target, rel.Replace('/', Path.DirectorySeparatorChar));
                        string bk = null;
                        string dir = Path.GetDirectoryName(dest);
                        if (!Directory.Exists(dir)) Directory.CreateDirectory(dir);
                        if (File.Exists(dest))
                        {
                            bk = Path.Combine(backup, rel.Replace('/', Path.DirectorySeparatorChar));
                            Directory.CreateDirectory(Path.GetDirectoryName(bk));
                            File.Copy(dest, bk, true);
                        }
                        string tmp = dest + ".update_new";
                        File.Copy(src, tmp, true);
                        if (File.Exists(dest)) File.SetAttributes(dest, FileAttributes.Normal);
                        File.Copy(tmp, dest, true);
                        File.Delete(tmp);
                        applied.Add(new KeyValuePair<string, string>(dest, bk));
                    }
                    foreach (string rel in deletes)
                    {
                        string dest = Path.Combine(target, rel.Replace('/', Path.DirectorySeparatorChar));
                        if (File.Exists(dest))
                        {
                            string bk = Path.Combine(backup, rel.Replace('/', Path.DirectorySeparatorChar));
                            Directory.CreateDirectory(Path.GetDirectoryName(bk));
                            File.Copy(dest, bk, true);
                            File.SetAttributes(dest, FileAttributes.Normal);
                            File.Delete(dest);
                            applied.Add(new KeyValuePair<string, string>(dest, bk));
                        }
                    }
                    string localManifest = Path.Combine(target, "file_manifest.json");
                    string manifestBk = null;
                    if (File.Exists(localManifest))
                    {
                        manifestBk = Path.Combine(backup, "file_manifest.json");
                        File.Copy(localManifest, manifestBk, true);
                    }
                    File.Copy(manifest, localManifest, true);
                    Log("更新成功：更新 " + pending.Count + " 个文件，删除 " + deletes.Count + " 个文件。备份：" + backup);
                }
                catch (Exception ex)
                {
                    Log("应用失败，开始回滚：" + ex);
                    for (int i = applied.Count - 1; i >= 0; i--)
                    {
                        KeyValuePair<string, string> op = applied[i];
                        try
                        {
                            if (!string.IsNullOrEmpty(op.Value) && File.Exists(op.Value))
                            {
                                Directory.CreateDirectory(Path.GetDirectoryName(op.Key));
                                File.Copy(op.Value, op.Key, true);
                            }
                            else if (File.Exists(op.Key))
                            {
                                File.Delete(op.Key);
                            }
                        }
                        catch (Exception rbEx) { Log("回滚单项失败：" + op.Key + " -> " + rbEx.Message); }
                    }
                    try
                    {
                        string localManifest = Path.Combine(target, "file_manifest.json");
                        string manifestBk = Path.Combine(backup, "file_manifest.json");
                        if (File.Exists(manifestBk)) File.Copy(manifestBk, localManifest, true);
                    }
                    catch { }
                    throw;
                }

                if (!string.IsNullOrEmpty(restart) && File.Exists(restart))
                {
                    try
                    {
                        ProcessStartInfo psi = new ProcessStartInfo(restart);
                        psi.WorkingDirectory = Path.GetDirectoryName(restart);
                        psi.UseShellExecute = false;
                        Process.Start(psi);
                        Log("已重新启动：" + restart);
                    }
                    catch (Exception ex) { Log("重启失败：" + ex.Message); }
                }
                return 0;
            }
            catch (Exception ex)
            {
                Log("更新器失败：" + ex);
                if (!quiet)
                {
                    try
                    {
                        System.Windows.Forms.MessageBox.Show(
                            "更新失败，已回滚并保留备份。\n\n" + ex.Message + "\n\n日志：" + _logPath,
                            "净影工作台 更新失败",
                            System.Windows.Forms.MessageBoxButtons.OK,
                            System.Windows.Forms.MessageBoxIcon.Error);
                    }
                    catch { }
                }
                return 1;
            }
        }

        private static string Require(Dictionary<string, string> a, string key)
        {
            string v;
            if (!a.TryGetValue(key, out v) || string.IsNullOrEmpty(v))
                throw new ArgumentException("缺少参数 --" + key);
            return v;
        }

        private static string NormalizeRel(string rel)
        {
            string r = (rel ?? "").Replace('\\', '/').Trim();
            if (r.StartsWith("/") || r.Contains("..") || r.Contains(":"))
                throw new InvalidDataException("非法相对路径：" + rel);
            return r;
        }

        private static void WaitForExit(int pid, int timeoutMs)
        {
            try
            {
                Process p = Process.GetProcessById(pid);
                Log("等待主程序退出：PID " + pid);
                p.WaitForExit(timeoutMs);
            }
            catch (ArgumentException) { }
            catch (Exception ex) { Log("等待主程序退出异常（忽略）：" + ex.Message); }
        }
    }
}