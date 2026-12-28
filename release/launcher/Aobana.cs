using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

static class Aobana
{
    [STAThread]
    static int Main(string[] args)
    {
        string dir = AppDomain.CurrentDomain.BaseDirectory;
#if DEV
        foreach (string place in new string[] { ".", "app", @"..\app" })
        {
            string at = Path.GetFullPath(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, place));
            if (File.Exists(Path.Combine(at, @"aobana\__main__.py"))) { dir = at; break; }
        }
        string python = OnPath("python.exe");
        string launcher = Path.Combine(dir, @"aobana\__main__.py");
        if (python == null || !File.Exists(launcher))
        {
            Fail("Aobana (dev): " + (python == null ? "no python.exe on PATH." : "missing " + launcher));
            return 1;
        }
        int first = 0;
        while (first < args.Length && args[first].IndexOf('=') > 0 && !args[first].StartsWith("-")) first++;
#else
        string python = Path.Combine(dir, @"python\pythonw.exe");
        string launcher = Path.Combine(dir, @"aobana\__main__.py");
        if (!File.Exists(python) || !File.Exists(launcher))
        {
            Fail("Aobanaのファイルが見つかりません。再インストールしてください。\n"
               + "Aobana's files are missing. Please reinstall.\n\n"
               + (File.Exists(python) ? launcher : python));
            return 1;
        }
        bool window = args.Length > 0 && args[0].StartsWith("--window=");
        int first = window ? 1 : 0;
#endif
        StringBuilder argv = new StringBuilder("-m aobana");
        for (int i = first; i < args.Length; i++) argv.Append(' ').Append(Quote(args[i]));
        try
        {
            ProcessStartInfo psi = new ProcessStartInfo(python, argv.ToString());
            psi.WorkingDirectory = dir;
            psi.UseShellExecute = false;
#if DEV
            for (int i = 0; i < first; i++)
            {
                int eq = args[i].IndexOf('=');
                psi.EnvironmentVariables[args[i].Substring(0, eq)] = Environment.ExpandEnvironmentVariables(args[i].Substring(eq + 1));
            }
            bool own = GetConsoleProcessList(new uint[4], 4) == 1;
            psi.EnvironmentVariables.Remove("AOBANA_APP_WINDOW");
            if (own) psi.EnvironmentVariables["AOBANA_APP_WINDOW"] = "1";
            Console.CancelKeyPress += delegate(object sender, ConsoleCancelEventArgs e) { e.Cancel = true; };
            return RunInWindow(psi, own);
#else
            if (window)
            {
                turn = new Mutex(false, @"Local\Aobana-" + Mark(dir.ToLowerInvariant() + "|" + args[0]
                                                              + "|" + Environment.GetEnvironmentVariable("AOBANA_DATA_DIR")));
                bool have = Take(0);
                for (int i = 0; i < 30 && !have; i++)
                {
                    ProcessStartInfo ask = new ProcessStartInfo(python, "-m aobana --open-only");
                    ask.WorkingDirectory = dir;
                    ask.UseShellExecute = false;
                    using (Process p = Process.Start(ask)) { p.WaitForExit(); if (p.ExitCode == 0) return 0; }
                    have = Take(1000);
                }
                AllocConsole();
                Console.Title = "Aobana";
                psi.FileName = Path.Combine(dir, @"python\python.exe");
                psi.EnvironmentVariables["AOBANA_APP_WINDOW"] = "1";
                Console.CancelKeyPress += delegate(object sender, ConsoleCancelEventArgs e) { e.Cancel = true; };
                return RunInWindow(psi, true);
            }
            bool only = Array.IndexOf(args, "--open-only") >= 0;
            string all = psi.Arguments;
            if (!only) psi.Arguments = all + " --open-only --say-port";
            int port;
            using (Process p = Process.Start(psi))
            {
                p.WaitForExit();
                port = p.ExitCode;
                if (only || port == 0) return port;
            }
            StartWindow(dir, "=" + port + all.Substring("-m aobana".Length));
            return 0;
#endif
        }
        catch (Exception e)
        {
            Fail("Aobanaを起動できませんでした。\nAobana could not start.\n\n" + e.Message);
            return 1;
        }
    }

    static int RunInWindow(ProcessStartInfo psi, bool own)
    {
        using (Process p = Process.Start(psi))
        {
            p.WaitForExit();
            int code = p.ExitCode;
#if !DEV
            try { turn.ReleaseMutex(); } catch (ApplicationException) { }
#endif
            if (own && code != 0 && code != 4 && code != 75 && code != unchecked((int)0xC000013A))
            {
                IntPtr at = GetConsoleWindow();
                if (IsIconic(at)) ShowWindow(at, 9);
                Console.WriteLine();
                Console.Write("Press Enter to close this window.");
                Console.ReadLine();
            }
            if (code == unchecked((int)0xC000013A)) TerminateProcess(new IntPtr(-1), code);
            return code;
        }
    }

    [DllImport("kernel32.dll")]
    static extern bool TerminateProcess(IntPtr process, int code);
    [DllImport("kernel32.dll")]
    static extern IntPtr GetConsoleWindow();
    [DllImport("user32.dll")]
    static extern bool IsIconic(IntPtr window);
    [DllImport("user32.dll")]
    static extern bool ShowWindow(IntPtr window, int how);

#if !DEV
    static Mutex turn;

    static bool Take(int ms)
    {
        try { return turn.WaitOne(ms); }
        catch (AbandonedMutexException) { return true; }
    }

    static string Mark(string text)
    {
        ulong h = 14695981039346656037UL;
        foreach (char c in text) h = unchecked((h ^ c) * 1099511628211UL);
        return h.ToString("x16");
    }

    [DllImport("kernel32.dll")]
    static extern bool AllocConsole();
    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr handle);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern bool CreateProcessW(string app, StringBuilder line, IntPtr pa, IntPtr ta, bool inherit, uint flags,
                                      IntPtr env, string dir, ref StartupInfo si, out ProcessInfo pi);

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct StartupInfo
    {
        public int cb; public string reserved, desktop, title;
        public int x, y, width, height, columns, rows, fill, flags;
        public short show, reserved2; public IntPtr reserved3, stdin, stdout, stderr;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct ProcessInfo { public IntPtr process, thread; public int pid, tid; }

    static void StartWindow(string dir, string rest)
    {
        string exe = Application.ExecutablePath;
        StartupInfo si = new StartupInfo();
        si.cb = Marshal.SizeOf(typeof(StartupInfo));
        si.flags = 1;
        si.show = 7;
        ProcessInfo pi;
        StringBuilder line = new StringBuilder(Quote(exe) + " --window" + rest);
        if (!CreateProcessW(exe, line, IntPtr.Zero, IntPtr.Zero, false, 0, IntPtr.Zero, dir, ref si, out pi))
            throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
        CloseHandle(pi.thread);
        CloseHandle(pi.process);
    }
#endif

#if DEV
    [DllImport("kernel32.dll")]
    static extern uint GetConsoleProcessList(uint[] ids, uint size);

    static string OnPath(string name)
    {
        foreach (string folder in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(';'))
        {
            if (folder.Trim().Length == 0 || folder.IndexOf(@"\WindowsApps", StringComparison.OrdinalIgnoreCase) >= 0) continue;
            try
            {
                string path = Path.Combine(Environment.ExpandEnvironmentVariables(folder.Trim().Trim('"')), name);
                if (File.Exists(path)) return path;
            }
            catch (ArgumentException) { }
        }
        return null;
    }

#endif
    static void Fail(string text)
    {
#if DEV
        if (Environment.GetEnvironmentVariable("AOBANA_DEV_EXE_PROBE") != null) { Console.Error.WriteLine(text); return; }
#endif
        MessageBox.Show(text, "Aobana", MessageBoxButtons.OK, MessageBoxIcon.Error);
    }

    static string Quote(string s)
    {
        if (s.Length > 0 && s.IndexOfAny(new char[] { ' ', '\t', '"' }) < 0) return s;
        StringBuilder b = new StringBuilder("\"");
        int slashes = 0;
        foreach (char c in s)
        {
            if (c == '\\') { slashes++; continue; }
            if (c == '"') b.Append('\\', slashes * 2 + 1);
            else b.Append('\\', slashes);
            slashes = 0;
            b.Append(c);
        }
        b.Append('\\', slashes * 2).Append('"');
        return b.ToString();
    }
}
