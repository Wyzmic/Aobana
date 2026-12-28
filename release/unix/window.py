import codecs
import json
import locale
import os
import signal
import sys
import threading
import urllib.request

NO_WINDOW = 97
QUIET_CODES = (0, 75)
MAX_LOG = 2_000_000
KILL_AFTER = 5000

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "app")

GROUND, BAR, LINE, TEXT, SOFT = "#181a1b", "#202225", "#3a3d44", "#f1f1f1", "#a0b0c0"
BUTTON, BUTTON_ON = "#2f3136", "#3d4047"
COLORS = [SOFT, "#ff7b72", "#7ee787", "#e3b341", "#79b8ff", "#d2a8ff", "#76e3ea", TEXT]
FIXED = ("Noto Sans Mono CJK JP", "Source Han Mono", "IPAGothic", "TakaoGothic", "VL Gothic")
PROPORTIONAL = ("Noto Sans CJK JP", "Source Han Sans", "IPAPGothic", "TakaoPGothic", "VL PGothic")

WORDS = {
    "ja": {
        "open": "ブラウザで開く", "quit": "Aobana を終了", "again": "もう一度起動", "close": "閉じる",
        "cancel": "キャンセル", "copy": "コピー", "all": "すべて選択",
        "note": "このウィンドウを閉じると、Aobana も終了します。",
        "quitting": "終了しています…",
        "ask": "処理の途中です。終了すると中止します。",
        "stopped": "Aobana が停止しました（終了コード {code}）。",
        "failed": "Aobana を起動できませんでした: {why}",
    },
    "en": {
        "open": "Open in browser", "quit": "Quit Aobana", "again": "Start again", "close": "Close",
        "cancel": "Cancel", "copy": "Copy", "all": "Select all",
        "note": "Closing this window quits Aobana.",
        "quitting": "Quitting...",
        "ask": "Aobana is still working. Quitting stops it.",
        "stopped": "Aobana has stopped (exit code {code}).",
        "failed": "Aobana could not start: {why}",
    },
}


def app_paths():
    try:
        if APP not in sys.path:
            sys.path.insert(0, APP)
        from aobana import paths
        return paths
    except Exception:
        return None


def language(paths):
    try:
        with open(os.path.join(paths.STORE_DIR, "browser-settings.json"), encoding="utf-8") as fh:
            chosen = json.load(fh)["items"]["lang"]
        if chosen in WORDS:
            return chosen
    except Exception:
        pass
    try:
        name = locale.setlocale(locale.LC_MESSAGES, "")
    except Exception:
        name = os.environ.get("LANG") or ""
    return "ja" if name.startswith("ja") else "en"


class Screen:

    def __init__(self, text, on_window):
        self.text, self.on_window = text, on_window
        self.reset()

    def reset(self):
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.state, self.code, self.color, self.returned = "", "", "", False

    def feed(self, data):
        at_end = self.text.yview()[1] > 0.999
        run = []
        self.text.configure(state="normal")

        def flush():
            if run:
                self.text.insert("end-1c", "".join(run), self.color)
                run.clear()
        for c in self.decoder.decode(data):
            if self.state == "esc":
                self.state, self.code = {"[": "csi", "]": "osc"}.get(c, ""), ""
            elif self.state == "csi":
                if "\x40" <= c <= "\x7e":
                    flush()
                    self.state = ""
                    self.control(c)
                else:
                    self.code += c
            elif self.state == "osc":
                self.state = "" if c == "\a" else "osc-esc" if c == "\x1b" else "osc"
            elif self.state == "osc-esc":
                self.state = ""
            elif c == "\x1b":
                self.state = "esc"
            elif c == "\r":
                self.returned = True
            else:
                if self.returned:
                    self.returned = False
                    if c != "\n":
                        flush()
                        self.text.delete("end-1c linestart", "end-1c")
                if c in "\n\t" or c >= " " and c != "\x7f":
                    run.append(c)
        flush()
        if (self.text.count("1.0", "end", "chars", return_ints=True) or 0) > MAX_LOG:
            self.text.delete("1.0", f"1.0 + {MAX_LOG // 4} chars lineend + 1 chars")
        self.text.configure(state="disabled")
        if at_end:
            self.text.see("end")

    def control(self, final):
        if final == "t" and self.code in ("1", "2"):
            self.on_window(self.code == "2")
        elif final == "m":
            for part in self.code.split(";"):
                n = int(part) if part.isdigit() else 0
                if n in (0, 39):
                    self.color = ""
                elif 30 <= n <= 37 or 90 <= n <= 97:
                    self.color = f"c{n % 10}"


class Window:
    def __init__(self, tk, ttk, font):
        self.tk = tk
        self.paths = app_paths()
        self.port = 5000
        self.child, self.master = 0, -1
        self.placed = self.quitting = self.asking = False
        # The class is the menu entry's StartupWMClass: the dock then shows Aobana's name and flower
        self.root = root = tk.Tk(className="aobana")
        root.withdraw()
        root.title("Aobana")
        self.px = px = max(1.0, root.winfo_fpixels("1i") / 96)
        self.icon()
        families = set(font.families(root))
        self.fixed = font.nametofont("TkFixedFont", root).copy()
        self.plain = font.nametofont("TkDefaultFont", root).copy()
        for copy, names in ((self.fixed, FIXED), (self.plain, PROPORTIONAL)):
            for name in names:
                if name in families:
                    copy.configure(family=name)
                    break
            copy.configure(size=10)
        root.configure(bg=GROUND)
        root.minsize(int(420 * px), int(200 * px))
        width, height = int(900 * px), int(520 * px)
        # In the middle, of the left screen when there are two: opened minimized, it would come back in a corner
        across, down = root.winfo_screenwidth(), root.winfo_screenheight()
        left, top = (min(across, down * 16 // 9) - width) // 2, (down - height) // 2
        root.geometry(f"{width}x{height}+{max(0, left)}+{max(0, top)}")
        self.bar = tk.Frame(root, bg=BAR)
        self.bar.pack(side="bottom", fill="x")
        tk.Frame(root, bg=LINE, height=1).pack(side="bottom", fill="x")
        self.first = self.button()
        self.second = self.button()
        self.note = tk.Label(self.bar, bg=BAR, fg=SOFT, font=self.plain, anchor="w", bd=0)
        self.first.pack(side="left", padx=(int(12 * px), 0), pady=int(8 * px))
        self.note.pack(side="left", fill="x", expand=True, padx=int(12 * px))
        self.second.pack(side="right", padx=(0, int(12 * px)), pady=int(8 * px), before=self.note)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.layout("Log.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        style.configure("Log.TScrollbar", troughcolor=GROUND, bordercolor=GROUND, background=BUTTON_ON,
                        lightcolor=BUTTON_ON, darkcolor=BUTTON_ON, width=int(10 * px), arrowsize=int(10 * px),
                        gripcount=0, relief="flat")
        # Nothing to scroll: the bar is not seen, its room stays
        style.map("Log.TScrollbar", **{option: [("disabled", GROUND), ("active", "#5b6576")]
                                       for option in ("background", "lightcolor", "darkcolor", "bordercolor")})
        scroll = ttk.Scrollbar(root, orient="vertical", style="Log.TScrollbar")
        scroll.pack(side="right", fill="y")
        self.text = text = tk.Text(root, bg=GROUND, fg=TEXT, font=self.fixed, wrap="char", bd=0,
                                   highlightthickness=0, padx=int(10 * px), pady=int(8 * px), insertwidth=0,
                                   selectbackground="#2b73dc", selectforeground="#ffffff",
                                   inactiveselectbackground="#2b73dc", state="disabled",
                                   yscrollcommand=scroll.set)
        scroll.configure(command=text.yview)
        text.pack(side="left", fill="both", expand=True)
        for i, color in enumerate(COLORS):
            text.tag_configure(f"c{i}", foreground=color)
        text.tag_raise("sel")
        self.screen = Screen(text, self.place)
        self.menu = tk.Menu(root, tearoff=False, font=self.plain)
        text.bind("<Button-3>", self.popup)
        text.bind("<Button-1>", lambda e: text.focus_set())
        for key in ("<Control-c>", "<Control-C>"):
            root.bind(key, self.control_c)
        root.bind("<Control-a>", self.select_all)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Map>", self.relabel)
        self.relabel()

    def icon(self):
        try:
            self.icons = [self.tk.PhotoImage(file=os.path.join(APP, "static", "aobana.svg"), master=self.root,
                                             format=f"svg -scaletowidth {size}") for size in (256, 128, 64, 48, 32, 16)]
            self.root.iconphoto(True, *self.icons)
        except self.tk.TclError:
            pass

    def button(self):
        px = self.px
        return self.tk.Button(self.bar, font=self.plain, bg=BUTTON, fg=TEXT, activebackground=BUTTON_ON,
                              activeforeground=TEXT, disabledforeground=SOFT, relief="flat", bd=0,
                              highlightthickness=1, highlightbackground=LINE, highlightcolor=SOFT,
                              padx=int(12 * px), pady=int(5 * px))

    def relabel(self, _event=None):
        w = self.words = WORDS[language(self.paths)]
        if self.quitting:
            first, second, note = None, None, w["quitting"]
        elif self.asking:
            first, second, note = (w["cancel"], self.keep), (w["quit"], self.stop), w["ask"]
        elif self.child:
            first, second, note = (w["open"], self.open_page), (w["quit"], self.close), w["note"]
        else:
            first, second, note = (w["again"], self.start), (w["close"], self.close), ""
        for button, what in ((self.first, first), (self.second, second)):
            if what:
                button.configure(text=what[0], command=what[1], state="normal")
            else:
                button.configure(state="disabled")
        self.note.configure(text=note, fg=TEXT if self.asking else SOFT)

    def place(self, minimized):
        if self.quitting:
            return
        self.placed = True
        if minimized:
            self.root.iconify()
        else:
            self.show()

    def show(self):
        self.placed = True
        self.root.deiconify()
        self.root.lift()

    def start(self):
        import pty
        env = {k: v for k, v in os.environ.items() if k not in ("WINDOWID", "AOBANA_NO_TERMINAL")}
        env.update(TERM="xterm-256color", AOBANA_APP_WINDOW="1", AOBANA_WINDOW_PID=str(os.getpid()))
        try:
            self.port = self.paths.server_port()
        except Exception:
            pass
        args = [sys.executable, "-m", "aobana"]
        self.screen.reset()
        try:
            pid, fd = pty.fork()
        except OSError as exc:
            return self.ended(self.words["failed"].format(why=exc))
        if pid == 0:
            try:
                # Started in the background, as after an update, a program ignores Ctrl+C, and so would the server
                for sig in (signal.SIGINT, signal.SIGQUIT, signal.SIGHUP):
                    signal.signal(sig, signal.SIG_DFL)
                os.execve(args[0], args, env)
            finally:
                os._exit(127)
        self.child, self.master = pid, fd
        self.size()
        self.root.createfilehandler(fd, self.tk.READABLE, self.read)
        done, tell = os.pipe()

        def wait():
            code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
            os.write(tell, str(code).encode())
            os.close(tell)
        threading.Thread(target=wait, daemon=True).start()

        def told(_fd, _mask):
            self.root.deletefilehandler(done)
            code = int(os.read(done, 32) or b"1")
            os.close(done)
            self.finished(code)
        self.root.createfilehandler(done, self.tk.READABLE, told)
        self.root.after(2500, lambda: self.placed or self.child != pid or self.place(False))
        self.relabel()

    def size(self):
        import fcntl
        import struct
        import termios
        fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 140, 0, 0))

    def read(self, fd=None, _mask=None):
        try:
            data = os.read(self.master, 65536)
        except OSError:
            data = b""
        if not data:
            self.root.deletefilehandler(self.master)
            return False
        self.screen.feed(data)
        # launcher.py asks for a minimized window before anything else is written: without that, it is shown
        if not self.placed:
            self.place(False)
        return True

    def finished(self, code):
        import select
        while select.select([self.master], [], [], 0)[0] and self.read():
            pass
        self.root.deletefilehandler(self.master)
        os.close(self.master)
        self.child, self.master, self.asking = 0, -1, False
        # Started twice at once: the other one has the port and its own window
        if self.quitting or code in QUIET_CODES or "data_dir" in self.ask_server("api/library"):
            return self.root.destroy()
        self.ended(self.words["stopped"].format(code=code))

    def ended(self, message):
        self.screen.reset()
        self.screen.feed(f"\n\x1b[31m{message}\x1b[0m\n".encode())
        self.text.see("end")
        self.relabel()
        self.show()

    def ask_server(self, address):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/{address}", timeout=1) as r:
                return dict(json.loads(r.read().decode("utf-8")))
        except Exception:
            return {}

    def working(self):
        now = self.ask_server("api/activity")
        return any(now.get(work) for work in ("index", "check", "match", "moving"))

    def close(self):
        if not self.child:
            return self.root.destroy()
        if self.quitting:
            return None
        if self.asking or self.working():
            self.asking = True
            self.relabel()
            return self.show()
        return self.stop()

    def keep(self):
        self.asking = False
        self.relabel()

    def stop(self):
        if not self.child:
            return self.root.destroy()
        self.quitting, self.asking = True, False
        self.relabel()
        pid = self.child
        os.write(self.master, b"\x03")

        def kill():
            if self.child == pid:
                try:
                    os.killpg(pid, signal.SIGKILL)
                except OSError:
                    pass
        self.root.after(KILL_AFTER, kill)

    def open_page(self):
        import subprocess
        threading.Thread(target=subprocess.run, args=([sys.executable, "-m", "aobana", "--open-only"],),
                         kwargs={"stdin": subprocess.DEVNULL}, daemon=True).start()

    def selected(self):
        return bool(self.text.tag_ranges("sel"))

    def copy(self):
        if self.selected():
            self.root.clipboard_clear()
            self.root.clipboard_append(self.text.get("sel.first", "sel.last"))

    def control_c(self, _event=None):
        if self.selected():
            self.copy()
        else:
            self.close()
        return "break"

    def select_all(self, _event=None):
        self.text.tag_add("sel", "1.0", "end-1c")
        return "break"

    def popup(self, event):
        self.menu.delete(0, "end")
        self.menu.add_command(label=self.words["copy"], command=self.copy,
                              state="normal" if self.selected() else "disabled")
        self.menu.add_command(label=self.words["all"], command=self.select_all)
        self.menu.tk_popup(event.x_root, event.y_root)


def name_process():
    try:
        import ctypes
        ctypes.CDLL(None).prctl(15, b"aobana", 0, 0, 0)
    except Exception:
        pass


def main():
    name_process()
    try:
        import tkinter as tk
        from tkinter import font, ttk
        window = Window(tk, ttk, font)
        window.root.update_idletasks()
    except Exception as exc:
        print(f"Aobana's window could not open: {exc}", file=sys.stderr)
        return NO_WINDOW
    window.start()
    window.root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
