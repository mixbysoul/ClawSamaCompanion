// ClawSamaCompanion (이하 Companion) - Standalone Zero-Console Tray Launcher (winexe)
// Starts GPT-SoVITS (9880), claw_sama_adapter (18789), notify_server (18765),
// optional VOICEVOX (50021), and Claw Sama VRM desktop pet (claw-sama.exe)
// without console windows and with strict duplicate prevention.

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net.Sockets;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyTitle("ClawSamaCompanion by SoUL")]
[assembly: System.Reflection.AssemblyProduct("ClawSamaCompanion by SoUL")]
[assembly: System.Reflection.AssemblyVersion("1.0.0.0")]
[assembly: System.Reflection.AssemblyFileVersion("1.0.0.0")]

namespace ClawSamaCompanion
{
    static class Program
    {
        private const string MutexName = "Local\\ClawSamaCompanionLauncher_v1";
        private static readonly string CompanionDir = ResolveCompanionDir();
        private static string ResolveCompanionDir()
        {
            string b = AppDomain.CurrentDomain.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar);
            if (File.Exists(Path.Combine(b, "notify_server.py"))) return b;
            string parent = Path.GetDirectoryName(b);
            if (parent != null && File.Exists(Path.Combine(parent, "notify_server.py"))) return parent;
            return b;
        }
        private static string ResolvePython(string exe)
        {
            string bundled = Path.Combine(CompanionDir, "python", exe);
            if (File.Exists(bundled)) return bundled;
            return Path.Combine(CompanionDir, @"Open-LLM-VTuber\.venv\Scripts", exe);
        }
        private static readonly string LogDir = Path.Combine(CompanionDir, "logs");
        private static readonly string LauncherLog = Path.Combine(LogDir, "launcher.log");
        private static readonly string VtuberPy = ResolvePython("python.exe");
        private static readonly string GsvDir = Path.Combine(CompanionDir, "GPT-SoVITS");
        private static readonly string GsvPy = Path.Combine(GsvDir, @".venv\Scripts\python.exe");
        private static readonly string AdapterScript = Path.Combine(CompanionDir, "claw_sama_adapter.py");
        private static readonly string NotifyScript = Path.Combine(CompanionDir, "notify_server.py");
        private static readonly string MicBridgeScript = Path.Combine(CompanionDir, "mic_hotkey_bridge.py");
        private static readonly string VtuberPyw = ResolvePython("pythonw.exe");
        private static readonly string VoicevoxExe = Path.Combine(CompanionDir, @"voicevox_engine\windows-cpu\run.exe");
        private static readonly string ClawDir = Path.Combine(CompanionDir, @"claw-sama-win32-x64\package");
        private static readonly string ClawExe = Path.Combine(ClawDir, "claw-sama.exe");
        private static readonly string ElectronShellDir = Path.Combine(CompanionDir, "electron-shell");
        private static readonly string ElectronExe = Path.Combine(ElectronShellDir, @"node_modules\electron\dist\electron.exe");
        private static readonly string StopScript = Path.Combine(CompanionDir, "stop_companion.ps1");
        private static readonly string WindowStatePath = Path.Combine(CompanionDir, "claw_sama_window_state.json");

        private static readonly object LogLock = new object();
        private static readonly object StateLock = new object();
        private static readonly List<Process> SpawnedProcesses = new List<Process>();
        private static NotifyIcon _trayIcon;
        private static Mutex _mutex;
        private static bool _shuttingDown;
        private static System.Threading.Timer _windowWatchTimer;
        private static IntPtr _restoredHwnd = IntPtr.Zero;
        private static RECT _lastSavedRect;
        private static bool _hasLastSavedRect;
        private static bool _suppressSaveUntilRestored;

        [StructLayout(LayoutKind.Sequential)]
        private struct RECT
        {
            public int Left;
            public int Top;
            public int Right;
            public int Bottom;
            public int Width { get { return Right - Left; } }
            public int Height { get { return Bottom - Top; } }
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct WINDOWPLACEMENT
        {
            public int length;
            public int flags;
            public int showCmd;
            public Point ptMinPosition;
            public Point ptMaxPosition;
            public RECT rcNormalPosition;
        }

        [DllImport("user32.dll")]
        private static extern bool SetForegroundWindow(IntPtr hWnd);

        [DllImport("user32.dll")]
        private static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);

        [DllImport("user32.dll")]
        private static extern bool GetWindowRect(IntPtr hWnd, out RECT lpRect);

        [DllImport("user32.dll")]
        private static extern bool GetWindowPlacement(IntPtr hWnd, ref WINDOWPLACEMENT lpwndpl);

        [DllImport("user32.dll")]
        private static extern bool SetWindowPos(IntPtr hWnd, IntPtr hWndInsertAfter, int X, int Y, int cx, int cy, uint uFlags);

        [DllImport("user32.dll")]
        private static extern bool IsIconic(IntPtr hWnd);

        [DllImport("user32.dll")]
        private static extern bool IsZoomed(IntPtr hWnd);

        [DllImport("user32.dll")]
        private static extern bool IsWindowVisible(IntPtr hWnd);

        [DllImport("user32.dll")]
        private static extern bool SetProcessDPIAware();

        private const int SW_SHOW = 5;
        private const int SW_RESTORE = 9;
        private const uint SWP_NOZORDER = 0x0004;
        private const uint SWP_NOACTIVATE = 0x0010;
        private const int MIN_WIDTH = 260;
        private const int MIN_HEIGHT = 320;

        [STAThread]
        static void Main(string[] args)
        {
            try { SetProcessDPIAware(); } catch { }
            Directory.CreateDirectory(LogDir);
            bool createdNew;
            _mutex = new Mutex(true, MutexName, out createdNew);
            if (!createdNew)
            {
                Log("Another ClawSamaCompanion instance is already running; focusing pet window.");
                FocusOrLaunchClawSama();
                return;
            }

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            try
            {
                Icon appIcon = LoadAppIcon();
                _trayIcon = new NotifyIcon
                {
                    Icon = appIcon,
                    Text = "ClawSamaCompanion by SoUL ver 1.0 (Starting...)",
                    Visible = true,
                    ContextMenuStrip = BuildContextMenu()
                };
                _trayIcon.DoubleClick += (s, e) => FocusOrLaunchClawSama();
                Application.ApplicationExit += (s, e) => CleanupTray();

                Log("=== ClawSamaCompanion starting ===");
                StartWindowWatcher();
                ThreadPool.QueueUserWorkItem(_ => StartAllServices(notifyUser: false));

                Application.Run();
            }
            catch (Exception ex)
            {
                Log("FATAL: " + ex);
                MessageBox.Show(
                    "ClawSamaCompanion by SoUL ver 1.0 error:\n" + ex.Message + "\n\nLog: " + LauncherLog,
                    "ClawSamaCompanion by SoUL ver 1.0",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
            }
            finally
            {
                CleanupTray();
                if (_mutex != null)
                {
                    try { _mutex.ReleaseMutex(); } catch { }
                    _mutex.Dispose();
                }
            }
        }

        private static Icon LoadAppIcon()
        {
            try
            {
                string icoPath = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "claw-sama.ico");
                if (File.Exists(icoPath))
                    return new Icon(icoPath);
                return Icon.ExtractAssociatedIcon(Application.ExecutablePath) ?? SystemIcons.Application;
            }
            catch
            {
                return SystemIcons.Application;
            }
        }

        private static ContextMenuStrip BuildContextMenu()
        {
            var menu = new ContextMenuStrip();
            menu.Items.Add("펫 창 표시 / 앞으로", null, (s, e) => FocusOrLaunchClawSama());
            menu.Items.Add("설정창 열기 / 닫기 (F4)", null, (s, e) => ThreadPool.QueueUserWorkItem(_ => SendUiControl("{\"toggleSettings\":true}")));
            menu.Items.Add("UI 버튼 표시 / 숨김 해제 (F8)", null, (s, e) => ThreadPool.QueueUserWorkItem(_ => SendUiControl("{\"hideUI\":false}")));
            menu.Items.Add("캐릭터 사이즈/위치 초기화", null, (s, e) => ThreadPool.QueueUserWorkItem(_ => SendUiControl("{\"resetCamera\":true}")));
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("상태 확인 (Health)", null, (s, e) => ShowHealthDialog());
            menu.Items.Add("테스트 알림 보내기", null, (s, e) => ThreadPool.QueueUserWorkItem(_ => SendTestNotification()));
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("서비스 전체 재시작", null, (s, e) => ThreadPool.QueueUserWorkItem(_ => RestartAllServices()));
            menu.Items.Add("로그 폴더 열기", null, (s, e) => OpenLogsFolder());
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("전체 종료 (Exit All)", null, (s, e) => ExitAll());
            return menu;
        }

        private static void SendUiControl(string jsonBody)
        {
            try
            {
                byte[] bytes = Encoding.UTF8.GetBytes(jsonBody);
                var req = (HttpWebRequest)WebRequest.Create("http://127.0.0.1:18789/adapter/ui");
                req.Method = "POST";
                req.ContentType = "application/json; charset=utf-8";
                req.ContentLength = bytes.Length;
                req.Timeout = 5000;
                using (var stream = req.GetRequestStream())
                {
                    stream.Write(bytes, 0, bytes.Length);
                }
                using (var resp = req.GetResponse()) { }
                Log("[UI] Dispatched /adapter/ui " + jsonBody);
            }
            catch (Exception ex)
            {
                Log("[ERROR] SendUiControl failed: " + ex.Message);
            }
        }

        private static void SetTrayText(string text)
        {
            if (_trayIcon == null) return;
            try
            {
                // NotifyIcon.Text max length is 63 chars
                _trayIcon.Text = text.Length > 63 ? text.Substring(0, 63) : text;
            }
            catch { }
        }

        private static void ShowBalloon(string title, string text, ToolTipIcon icon)
        {
            if (_trayIcon == null) return;
            try { _trayIcon.ShowBalloonTip(3000, title, text, icon); } catch { }
        }

        private static void Log(string msg)
        {
            string line = string.Format("[{0:yyyy-MM-dd HH:mm:ss.fff}] {1}{2}", DateTime.Now, msg, Environment.NewLine);
            lock (LogLock)
            {
                try { File.AppendAllText(LauncherLog, line, Encoding.UTF8); } catch { }
            }
        }

        private static bool IsPortListening(int port)
        {
            try
            {
                using (var client = new TcpClient())
                {
                    var result = client.BeginConnect("127.0.0.1", port, null, null);
                    bool ok = result.AsyncWaitHandle.WaitOne(TimeSpan.FromMilliseconds(350));
                    if (ok && client.Connected)
                    {
                        client.EndConnect(result);
                        return true;
                    }
                    return false;
                }
            }
            catch
            {
                return false;
            }
        }

        private static bool WaitPort(int port, string name, int timeoutSec)
        {
            var sw = Stopwatch.StartNew();
            while (sw.Elapsed.TotalSeconds < timeoutSec && !_shuttingDown)
            {
                if (IsPortListening(port))
                {
                    Log(string.Format("[OK] {0} listening on 127.0.0.1:{1} ({2:F1}s)", name, port, sw.Elapsed.TotalSeconds));
                    return true;
                }
                Thread.Sleep(500);
            }
            Log(string.Format("[WARN] {0} did not open port {1} within {2}s", name, port, timeoutSec));
            return false;
        }

        private static void StartHiddenProcess(string name, string fileName, string args, string workDir, string logPrefix)
        {
            if (!File.Exists(fileName))
            {
                Log("[ERROR] Missing executable for " + name + ": " + fileName);
                return;
            }

            string outLog = Path.Combine(LogDir, logPrefix + ".out.log");
            string errLog = Path.Combine(LogDir, logPrefix + ".err.log");

            var psi = new ProcessStartInfo
            {
                FileName = fileName,
                Arguments = args,
                WorkingDirectory = workDir,
                UseShellExecute = false,
                CreateNoWindow = true,
                WindowStyle = ProcessWindowStyle.Hidden,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8
            };

            // Python children must run in UTF-8 mode: default cp949 console
            // encoding makes GPT-SoVITS fail (400) printing the Japanese
            // prompt text, and garbles Korean log lines.
            psi.EnvironmentVariables["PYTHONUTF8"] = "1";
            psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";

            var proc = new Process { StartInfo = psi, EnableRaisingEvents = true };
            object fLock = new object();
            proc.OutputDataReceived += (s, e) =>
            {
                if (e.Data == null) return;
                lock (fLock) { try { File.AppendAllText(outLog, e.Data + Environment.NewLine, Encoding.UTF8); } catch { } }
            };
            proc.ErrorDataReceived += (s, e) =>
            {
                if (e.Data == null) return;
                lock (fLock) { try { File.AppendAllText(errLog, e.Data + Environment.NewLine, Encoding.UTF8); } catch { } }
            };
            proc.Exited += (s, e) =>
            {
                Log(string.Format("[EXIT] {0} (PID={1}) exited code={2}", name, proc.Id, proc.ExitCode));
            };

            try
            {
                // Rotate huge old logs lightly (just truncate header marker? No, preserve existing files per safety rule -> append separator)
                File.AppendAllText(outLog, Environment.NewLine + "=== START " + DateTime.Now.ToString("o") + " ===" + Environment.NewLine, Encoding.UTF8);
                File.AppendAllText(errLog, Environment.NewLine + "=== START " + DateTime.Now.ToString("o") + " ===" + Environment.NewLine, Encoding.UTF8);
                if (proc.Start())
                {
                    proc.BeginOutputReadLine();
                    proc.BeginErrorReadLine();
                    lock (SpawnedProcesses) { SpawnedProcesses.Add(proc); }
                    Log(string.Format("[START] {0} PID={1}", name, proc.Id));
                }
            }
            catch (Exception ex)
            {
                Log("[ERROR] Failed to start " + name + ": " + ex.Message);
            }
        }

        private static void StartAllServices(bool notifyUser)
        {
            SetTrayText("ClawSamaCompanion by SoUL ver 1.0 (Starting...)");

            // 1. Optional VOICEVOX (50021)
            if (!IsPortListening(50021) && File.Exists(VoicevoxExe))
            {
                StartHiddenProcess("VOICEVOX", VoicevoxExe, "--host 127.0.0.1 --port 50021", Path.GetDirectoryName(VoicevoxExe), "voicevox");
            }
            else if (IsPortListening(50021))
            {
                Log("[SKIP] VOICEVOX already listening on 50021");
            }

            // 2. GPT-SoVITS api_v2.py (9880)
            if (!IsPortListening(9880) && File.Exists(GsvPy))
            {
                StartHiddenProcess("GPT-SoVITS api_v2", GsvPy, "api_v2.py -a 127.0.0.1 -p 9880", GsvDir, "gpt_sovits_api");
            }
            else
            {
                Log("[SKIP] GPT-SoVITS already listening on 9880");
            }

            // 3. Claw Sama standalone adapter (18789)
            if (!IsPortListening(18789))
            {
                StartHiddenProcess("Claw Sama Adapter", VtuberPy, "\"" + AdapterScript + "\"", CompanionDir, "claw_sama_adapter");
            }
            else
            {
                Log("[SKIP] Claw Sama Adapter already listening on 18789");
            }

            // 4. notify_server.py (18765)
            if (!IsPortListening(18765))
            {
                StartHiddenProcess("Notify Server", VtuberPy, "\"" + NotifyScript + "\"", CompanionDir, "notify_server");
            }
            else
            {
                Log("[SKIP] Notify Server already listening on 18765");
            }

            bool okAdapter = WaitPort(18789, "Claw Sama Adapter", 20);
            bool okNotify = WaitPort(18765, "Notify Server", 20);
            bool okGsv = IsPortListening(9880) || !File.Exists(GsvPy) || WaitPort(9880, "GPT-SoVITS", 60);

            // 4b. Mic hotkey bridge (18766 single-instance lock) - formerly NyanyangMicBridge task
            if (!IsPortListening(18766))
            {
                StartHiddenProcess("Mic Hotkey Bridge", VtuberPyw, "\"" + MicBridgeScript + "\"", CompanionDir, "mic_hotkey_bridge");
            }

            // 5. Launch Claw Sama VRM Desktop Pet GUI (after adapter is up so SSE connects immediately)
            FocusOrLaunchClawSama();
            Thread.Sleep(1500);

            bool okClaw = FindPetProcess() != null;
            if (okGsv && okAdapter && okNotify && okClaw)
            {
                SetTrayText("ClawSamaCompanion (이하 Companion) (Running)");
                Log("=== All services ready ===");
                if (notifyUser) ShowBalloon("ClawSamaCompanion by SoUL ver 1.0", "모든 서비스와 펫 창이 준비되었습니다.", ToolTipIcon.Info);
            }
            else
            {
                SetTrayText("ClawSamaCompanion (이하 Companion) (Partial)");
                string warn = string.Format("GPT-SoVITS:{0} Adapter:{1} Notify:{2} Pet:{3}", okGsv ? "OK" : "FAIL", okAdapter ? "OK" : "FAIL", okNotify ? "OK" : "FAIL", okClaw ? "OK" : "FAIL");
                Log("[WARN] Partial startup: " + warn);
                ShowBalloon("ClawSamaCompanion by SoUL ver 1.0", "일부 서비스 시작 실패: " + warn + "\nlogs\\launcher.log 확인", ToolTipIcon.Warning);
            }
        }

        private static Process FindPetProcess()
        {
            foreach (var p in Process.GetProcessesByName("electron"))
            {
                if (p.MainWindowTitle == "ClawSamaCompanion by SoUL ver 1.0" || p.MainWindowTitle == "Claw Sama") return p;
            }
            var tauri = Process.GetProcessesByName("claw-sama");
            if (tauri.Length > 0) return tauri[0];
            return null;
        }

        private static void FocusOrLaunchClawSama()
        {
            var existing = FindPetProcess();
            if (existing != null)
            {
                IntPtr hWnd = existing.MainWindowHandle;
                if (hWnd != IntPtr.Zero)
                {
                    ShowWindow(hWnd, SW_RESTORE);
                    ShowWindow(hWnd, SW_SHOW);
                    SetForegroundWindow(hWnd);
                }
                Log("[SKIP] Claw Sama pet already running (PID=" + existing.Id + " Name=" + existing.ProcessName + ")");
                return;
            }

            // Prefer Electron shell (editable frontend: all 15 direct actions, camera state save/restore, unhide UI toggle)
            if (File.Exists(ElectronExe) && File.Exists(Path.Combine(ElectronShellDir, "main.js")))
            {
                try
                {
                    var psi = new ProcessStartInfo
                    {
                        FileName = ElectronExe,
                        Arguments = ".",
                        WorkingDirectory = ElectronShellDir,
                        UseShellExecute = false
                    };
                    var proc = Process.Start(psi);
                    if (proc != null)
                    {
                        lock (SpawnedProcesses) { SpawnedProcesses.Add(proc); }
                        Log("[START] Claw Sama Electron shell PID=" + proc.Id);
                    }
                    return;
                }
                catch (Exception ex)
                {
                    Log("[WARN] Electron shell failed (" + ex.Message + "), falling back to prebuilt claw-sama.exe");
                }
            }

            if (!File.Exists(ClawExe))
            {
                Log("[ERROR] Missing claw-sama.exe: " + ClawExe);
                return;
            }

            try
            {
                var psi = new ProcessStartInfo
                {
                    FileName = ClawExe,
                    WorkingDirectory = ClawDir,
                    UseShellExecute = false
                };
                string extraArgs = Environment.GetEnvironmentVariable("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS");
                if (string.IsNullOrWhiteSpace(extraArgs))
                {
                    extraArgs = "--autoplay-policy=no-user-gesture-required";
                }
                else if (!extraArgs.Contains("--autoplay-policy"))
                {
                    extraArgs += " --autoplay-policy=no-user-gesture-required";
                }
                psi.EnvironmentVariables["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = extraArgs;

                var proc = Process.Start(psi);
                if (proc != null)
                {
                    lock (SpawnedProcesses) { SpawnedProcesses.Add(proc); }
                    Log("[START] claw-sama.exe PID=" + proc.Id + " WebView2Args=" + extraArgs);
                }
            }
            catch (Exception ex)
            {
                Log("[ERROR] Failed to launch claw-sama.exe: " + ex.Message);
            }
        }

        private static string HttpGet(string url)
        {
            try
            {
                var req = (HttpWebRequest)WebRequest.Create(url);
                req.Timeout = 2000;
                using (var resp = req.GetResponse())
                using (var sr = new StreamReader(resp.GetResponseStream(), Encoding.UTF8))
                {
                    return sr.ReadToEnd();
                }
            }
            catch (Exception ex)
            {
                return "ERR: " + ex.Message;
            }
        }

        private static void ShowHealthDialog()
        {
            string msg =
                "GPT-SoVITS (9880): " + (IsPortListening(9880) ? "ONLINE" : "OFFLINE") + "\n" +
                "Adapter    (18789): " + (IsPortListening(18789) ? "ONLINE" : "OFFLINE") + "\n" +
                "Notify     (18765): " + (IsPortListening(18765) ? "ONLINE" : "OFFLINE") + "\n" +
                "VOICEVOX   (50021): " + (IsPortListening(50021) ? "ONLINE" : "OFFLINE") + "\n" +
                "Companion (GUI): " + (FindPetProcess() != null ? "RUNNING" : "STOPPED") + "\n\n" +
                "Logs: " + LogDir;
            MessageBox.Show(msg, "ClawSamaCompanion by SoUL ver 1.0", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }

        private static void SendTestNotification()
        {
            try
            {
                string json = "{\"text\":\"" + ReadUserCallName() + ", Companion 실행 테스트입니다.\",\"emotion\":\"greeting\"}";
                byte[] bytes = Encoding.UTF8.GetBytes(json);
                var req = (HttpWebRequest)WebRequest.Create("http://127.0.0.1:18765/notify");
                req.Method = "POST";
                req.ContentType = "application/json; charset=utf-8";
                req.ContentLength = bytes.Length;
                req.Timeout = 5000;
                using (var stream = req.GetRequestStream())
                {
                    stream.Write(bytes, 0, bytes.Length);
                }
                using (var resp = req.GetResponse()) { }
                Log("[TEST] Sent test notification to 18765");
            }
            catch (Exception ex)
            {
                Log("[ERROR] SendTestNotification failed: " + ex.Message);
                ShowBalloon("ClawSamaCompanion by SoUL ver 1.0", "테스트 알림 실패: " + ex.Message, ToolTipIcon.Error);
            }
        }

        // User call name from first-run onboarding (Settings > Persona > Name settings).
        private static string ReadUserCallName()
        {
            try
            {
                string settingsPath = Path.Combine(CompanionDir, "claw_sama_settings.json");
                if (File.Exists(settingsPath))
                {
                    string text = File.ReadAllText(settingsPath, Encoding.UTF8);
                    Match m = Regex.Match(text, "\"userCallName\"\\s*:\\s*\"([^\"]*)\"");
                    if (m.Success && m.Groups[1].Value.Trim().Length > 0) return m.Groups[1].Value.Trim();
                }
            }
            catch { }
            return "SoUL 대표님";
        }

        private static void OpenLogsFolder()
        {
            try
            {
                Process.Start(new ProcessStartInfo { FileName = LogDir, UseShellExecute = true });
            }
            catch (Exception ex)
            {
                Log("[ERROR] OpenLogsFolder: " + ex.Message);
            }
        }

        private static void StopManagedServices()
        {
            Log("[STOP] Stopping ClawSamaCompanion (Companion) services...");
            // Run stop_companion.ps1 without killing self
            if (File.Exists(StopScript))
            {
                try
                {
                    var psi = new ProcessStartInfo
                    {
                        FileName = "powershell.exe",
                        Arguments = "-NoProfile -ExecutionPolicy Bypass -File \"" + StopScript + "\" -SkipLauncher",
                        UseShellExecute = false,
                        CreateNoWindow = true,
                        WindowStyle = ProcessWindowStyle.Hidden
                    };
                    var p = Process.Start(psi);
                    if (p != null) p.WaitForExit(15000);
                }
                catch (Exception ex)
                {
                    Log("[WARN] stop_companion.ps1 error: " + ex.Message);
                }
            }

            lock (SpawnedProcesses)
            {
                foreach (var p in SpawnedProcesses)
                {
                    try { if (!p.HasExited) p.Kill(); } catch { }
                }
                SpawnedProcesses.Clear();
            }
        }

        private static void RestartAllServices()
        {
            SaveCurrentClawWindowNow();
            SetTrayText("ClawSamaCompanion by SoUL ver 1.0 (Restarting...)");
            StopManagedServices();
            _restoredHwnd = IntPtr.Zero;
            Thread.Sleep(1500);
            StartAllServices(notifyUser: true);
        }

        private static void StartWindowWatcher()
        {
            _windowWatchTimer = new System.Threading.Timer(_ =>
            {
                if (_shuttingDown) return;
                try
                {
                    var proc = FindPetProcess();
                    if (proc == null)
                    {
                        _restoredHwnd = IntPtr.Zero;
                        return;
                    }
                    // Electron shell manages its own claw_sama_window_state.json natively
                    if (string.Equals(proc.ProcessName, "electron", StringComparison.OrdinalIgnoreCase))
                    {
                        return;
                    }
                    IntPtr hwnd = proc.MainWindowHandle;
                    if (hwnd == IntPtr.Zero || !IsWindowVisible(hwnd)) return;

                    if (hwnd != _restoredHwnd)
                    {
                        _suppressSaveUntilRestored = true;
                        RestoreWindowState(hwnd);
                        _restoredHwnd = hwnd;
                        _suppressSaveUntilRestored = false;
                        return;
                    }

                    if (!_suppressSaveUntilRestored)
                    {
                        SaveWindowStateIfChanged(hwnd, force: false);
                    }
                }
                catch { }
            }, null, 500, 500);
        }

        private static bool TryLoadWindowState(out int x, out int y, out int width, out int height)
        {
            x = y = width = height = 0;
            try
            {
                if (!File.Exists(WindowStatePath)) return false;
                string json = File.ReadAllText(WindowStatePath, Encoding.UTF8);
                x = ExtractInt(json, "x");
                y = ExtractInt(json, "y");
                width = ExtractInt(json, "width");
                height = ExtractInt(json, "height");
                if (width < 50 || height < 50) return false;
                return true;
            }
            catch (Exception ex)
            {
                Log("[WIN-STATE] Load failed: " + ex.Message);
                return false;
            }
        }

        private static int ExtractInt(string json, string key)
        {
            var m = Regex.Match(json, "\"" + Regex.Escape(key) + "\"\\s*:\\s*(-?\\d+)");
            if (!m.Success) throw new FormatException("Missing integer key: " + key);
            return int.Parse(m.Groups[1].Value);
        }

        private static Rectangle ClampToVisibleMonitors(int x, int y, int width, int height, out bool clamped)
        {
            clamped = false;
            Rectangle target = new Rectangle(x, y, Math.Max(MIN_WIDTH, width), Math.Max(MIN_HEIGHT, height));
            if (target.Width != width || target.Height != height) clamped = true;

            Screen bestScreen = null;
            int bestArea = -1;
            foreach (var scr in Screen.AllScreens)
            {
                Rectangle inter = Rectangle.Intersect(target, scr.WorkingArea);
                int area = inter.IsEmpty ? 0 : inter.Width * inter.Height;
                if (area > bestArea)
                {
                    bestArea = area;
                    bestScreen = scr;
                }
            }

            if (bestScreen == null || bestArea <= 0)
            {
                bestScreen = Screen.PrimaryScreen;
                clamped = true;
            }

            Rectangle wa = bestScreen.WorkingArea;
            int w = Math.Min(target.Width, wa.Width);
            int h = Math.Min(target.Height, wa.Height);
            int nx = target.X;
            int ny = target.Y;

            if (nx < wa.Left) { nx = wa.Left; clamped = true; }
            if (ny < wa.Top) { ny = wa.Top; clamped = true; }
            if (nx + w > wa.Right) { nx = Math.Max(wa.Left, wa.Right - w); clamped = true; }
            if (ny + h > wa.Bottom) { ny = Math.Max(wa.Top, wa.Bottom - h); clamped = true; }

            if (w != target.Width || h != target.Height) clamped = true;
            return new Rectangle(nx, ny, w, h);
        }

        private static void RestoreWindowState(IntPtr hwnd)
        {
            int x, y, w, h;
            if (!TryLoadWindowState(out x, out y, out w, out h))
            {
                Log("[WIN-STATE] No saved window state yet; keeping default position.");
                SaveWindowStateIfChanged(hwnd, force: true);
                return;
            }

            bool clamped;
            Rectangle rect = ClampToVisibleMonitors(x, y, w, h, out clamped);
            if (IsIconic(hwnd) || IsZoomed(hwnd))
            {
                ShowWindow(hwnd, SW_RESTORE);
            }

            // Apply twice briefly in case Tauri finishes initial layout sizing shortly after handle creation
            SetWindowPos(hwnd, IntPtr.Zero, rect.X, rect.Y, rect.Width, rect.Height, SWP_NOZORDER | SWP_NOACTIVATE);
            Thread.Sleep(250);
            if (hwnd != IntPtr.Zero && IsWindowVisible(hwnd) && !IsIconic(hwnd) && !IsZoomed(hwnd))
            {
                SetWindowPos(hwnd, IntPtr.Zero, rect.X, rect.Y, rect.Width, rect.Height, SWP_NOZORDER | SWP_NOACTIVATE);
            }

            RECT applied;
            if (GetWindowRect(hwnd, out applied))
            {
                _lastSavedRect = applied;
                _hasLastSavedRect = true;
            }
            Log(string.Format("[WIN-STATE] Restored x={0} y={1} w={2} h={3} (saved={4},{5},{6},{7}, clamped={8})",
                rect.X, rect.Y, rect.Width, rect.Height, x, y, w, h, clamped));
        }

        private static void SaveWindowStateIfChanged(IntPtr hwnd, bool force)
        {
            if (hwnd == IntPtr.Zero) return;

            RECT r;
            if (IsIconic(hwnd) || IsZoomed(hwnd))
            {
                // Preserve normal un-maximized/un-minimized bounds instead of -32000 or maximized size
                var wp = new WINDOWPLACEMENT();
                wp.length = Marshal.SizeOf(typeof(WINDOWPLACEMENT));
                if (!GetWindowPlacement(hwnd, ref wp)) return;
                r = wp.rcNormalPosition;
            }
            else
            {
                if (!GetWindowRect(hwnd, out r)) return;
            }

            if (r.Width < MIN_WIDTH || r.Height < MIN_HEIGHT) return;
            if (r.Left <= -10000 || r.Top <= -10000) return;

            lock (StateLock)
            {
                if (!force && _hasLastSavedRect &&
                    r.Left == _lastSavedRect.Left &&
                    r.Top == _lastSavedRect.Top &&
                    r.Width == _lastSavedRect.Width &&
                    r.Height == _lastSavedRect.Height)
                {
                    return;
                }

                try
                {
                    string json = string.Format(
                        "{{\n  \"x\": {0},\n  \"y\": {1},\n  \"width\": {2},\n  \"height\": {3},\n  \"updated_at\": \"{4:yyyy-MM-ddTHH:mm:ss.fffzzz}\"\n}}\n",
                        r.Left, r.Top, r.Width, r.Height, DateTimeOffset.Now
                    );
                    string tmp = WindowStatePath + ".tmp";
                    File.WriteAllText(tmp, json, new UTF8Encoding(false));
                    if (File.Exists(WindowStatePath))
                        File.Replace(tmp, WindowStatePath, null);
                    else
                        File.Move(tmp, WindowStatePath);

                    _lastSavedRect = r;
                    _hasLastSavedRect = true;
                    Log(string.Format("[WIN-STATE] Saved x={0} y={1} w={2} h={3}", r.Left, r.Top, r.Width, r.Height));
                }
                catch (Exception ex)
                {
                    Log("[WIN-STATE] Save failed: " + ex.Message);
                }
            }
        }

        private static void SaveCurrentClawWindowNow()
        {
            try
            {
                var procs = Process.GetProcessesByName("claw-sama");
                if (procs.Length > 0 && procs[0].MainWindowHandle != IntPtr.Zero)
                {
                    SaveWindowStateIfChanged(procs[0].MainWindowHandle, force: true);
                }
            }
            catch { }
        }

        private static void ExitAll()
        {
            _shuttingDown = true;
            SaveCurrentClawWindowNow();
            if (_windowWatchTimer != null)
            {
                try { _windowWatchTimer.Dispose(); } catch { }
                _windowWatchTimer = null;
            }
            SetTrayText("ClawSamaCompanion (이하 Companion) (Stopping...)");
            StopManagedServices();
            Log("=== ClawSamaCompanion exited cleanly ===");
            CleanupTray();
            Application.Exit();
        }

        private static void CleanupTray()
        {
            if (_trayIcon != null)
            {
                _trayIcon.Visible = false;
                _trayIcon.Dispose();
                _trayIcon = null;
            }
        }
    }
}
