import os
import socket
import subprocess
import sys
import threading
import time
import json
import urllib.request
import webbrowser

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, HERE)
from aobana import paths

HOST, PORT = "127.0.0.1", paths.server_port()
URL = f"http://{HOST}:{PORT}/"


def server_up():
    try:
        with socket.create_connection((HOST, PORT), timeout=0.3):
            return True
    except OSError:
        return False


def is_aobana():
    try:
        with urllib.request.urlopen(f"{URL}api/library", timeout=3) as r:
            return "data_dir" in json.loads(r.read().decode("utf-8"))
    except Exception:
        return False


def port_taken_message():
    # At a first start there is no config.json yet: the whole file is given, braces and all
    try:
        with open(paths.CONFIG_PATH, encoding="utf-8-sig") as fh:
            written = json.load(fh)
    except (OSError, ValueError):
        written = None
    if written and "port" in written:
        do_ja = (f"{paths.CONFIG_PATH}\nの  \"port\"  の番号を、1024〜65535 の空いている番号（5050 など）に"
                 f"変えて")
        do_en = (f"change the number after  \"port\"  in\n{paths.CONFIG_PATH}\nto any free number from 1024 to "
                 f"65535, such as 5050, ")
    elif written:
        do_ja = (f"{paths.CONFIG_PATH}\nの最初の {{ のすぐ後に  \"port\": 5050,  （1024〜65535 の空いている番号）を"
                 f"追加して")
        do_en = (f"write  \"port\": 5050,  (any free number from 1024 to 65535) right after the first {{ in\n"
                 f"{paths.CONFIG_PATH}\n")
    else:
        do_ja = (f"{paths.CONFIG_PATH}\nというファイルを作り、次の 1 行（番号は 1024〜65535 の空いているもの）を"
                 f"書いて保存し\n\n{{\"port\": 5050}}\n\nそのあと")
        do_en = (f"make the file\n{paths.CONFIG_PATH}\nwith this one line in it (any free number from 1024 to "
                 f"65535):\n\n{{\"port\": 5050}}\n\n")
    msg_ja = (f"ポート {PORT} は別のプログラムが使用しているため、Aobana を起動できません。\n\n"
              f"{do_ja}、もう一度起動してください。起動後は設定タブでも変更できます。")
    msg_en = (f"Another program is already using port {PORT}, so Aobana cannot start.\n\n"
              f"Give Aobana another port: {do_en}and start it again. Once it runs, the port can "
              f"also be changed in the Settings tab.")
    text = msg_ja + "\n\n" + msg_en
    print(text)
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, "Aobana", 0x30)
        except Exception:
            pass


# What Python exits with after an unhandled Ctrl+C: Windows' own code (0xC000013A, signed), else 128 + SIGINT
CTRL_C_CODE = -1073741510 if sys.platform == "win32" else 130
# Another program has the port: a box has said so, and Aobana.exe keeps no window open for it
PORT_TAKEN_CODE = 4
KEPT_TAB_WAIT = 1.5
UPDATE_TAB_WAIT = 8.0


def page_waiting():
    try:
        with urllib.request.urlopen(f"{URL}api/update", timeout=1) as r:
            return bool(json.loads(r.read().decode("utf-8")).get("page_waiting"))
    except Exception:
        return False


def take_kept_tab():
    try:
        os.remove(paths.KEPT_TAB_PATH)
        return True
    except OSError:
        return False


def take_start_place():
    try:
        with open(paths.START_PLACE_PATH, encoding="utf-8") as f:
            at = f.readline().strip()
        os.remove(paths.START_PLACE_PATH)
    except (OSError, UnicodeDecodeError):
        return ""
    # Only an address of this app, as routes_update _page_address writes it
    if not at.startswith("/") or at.startswith("//") or len(at) > 1500:
        return ""
    if any(ord(c) < 33 or ord(c) == 127 or c in "'\"\\" for c in at):
        return ""
    return at[1:]


def wait_and_open(proc=None, timeout=120.0, after_update=False, kept_tab=False, start=""):
    end = time.monotonic() + timeout
    tab_wait = UPDATE_TAB_WAIT if after_update else (KEPT_TAB_WAIT if kept_tab else 0.0)
    while time.monotonic() < end and (proc is None or proc.poll() is None):
        if server_up():
            # After an update, an older page polls every 2 s; after a kept tab, an open tab
            # retries every 0.2 s, so a closed tab delays launch by under a second instead of 8 s.
            if tab_wait > 0:
                wait_end = time.monotonic() + tab_wait
                while True:
                    if page_waiting():
                        return True
                    left = wait_end - time.monotonic()
                    if left <= 0:
                        break
                    time.sleep(min(0.2, left))
            webbrowser.open(URL + start)
            return True
        time.sleep(0.1)
    return False


def console_python():
    exe = sys.executable
    if os.path.basename(exe).lower() == "pythonw.exe":
        candidate = os.path.join(os.path.dirname(exe), "python.exe")
        if os.path.exists(candidate):
            return candidate
    return exe


def console_minimized():
    try:
        return not paths.console_shown()
    except Exception:
        return False


def windows_start_options():
    if sys.platform != "win32" or not console_minimized():
        return {}
    try:
        import ctypes
        if ctypes.windll.kernel32.GetConsoleWindow():
            return {}
    except Exception:
        return {}
    info = subprocess.STARTUPINFO()
    info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    info.wShowWindow = 7
    return {"startupinfo": info}


def console_programs():
    try:
        import ctypes
        from ctypes import wintypes
        k = ctypes.windll.kernel32
        window = k.GetConsoleWindow()
        if not window or not ctypes.windll.user32.IsWindowVisible(window):
            return None
        pids = (wintypes.DWORD * 64)()
        n = k.GetConsoleProcessList(pids, 64)
        if not 0 < n <= 64:
            return None

        def program(pid):
            handle = k.OpenProcess(0x1000, False, pid)
            if not handle:
                return None
            try:
                name = ctypes.create_unicode_buffer(1024)
                size = wintypes.DWORD(1024)
                if not k.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size)):
                    return None
                return os.path.basename(name.value).lower()
            finally:
                k.CloseHandle(handle)
        names = [program(pid) for pid in pids[:n]]
        return None if None in names else names
    except Exception:
        return None


def own_console():
    names = console_programs()
    ours = ("cmd.exe", "python.exe", "pythonw.exe", "py.exe")
    return bool(names) and all(name in ours or name.startswith("aobana") for name in names)


def app_window():
    if os.environ.get("AOBANA_APP_WINDOW") != "1":
        return False
    return sys.platform != "win32" or own_console()


def terminal_window(minimize, opened_for_us=None):
    if not (app_window() if opened_for_us is None else opened_for_us):
        return
    if sys.platform == "win32":
        try:
            import ctypes
            window = ctypes.windll.kernel32.GetConsoleWindow()
            if window:
                # SW_SHOWMINNOACTIVE; SW_RESTORE shows a minimized window again, a maximized one stays so
                if minimize or ctypes.windll.user32.IsIconic(window):
                    ctypes.windll.user32.ShowWindow(window, 7 if minimize else 9)
        except Exception:
            pass
        return
    try:
        if not sys.stdout.isatty():
            return
        sys.stdout.write("\033[2t" if minimize else "\033[1t")
        sys.stdout.flush()
    except Exception:
        return
    window = os.environ.get("WINDOWID")
    if sys.platform.startswith("linux") and window and os.environ.get("DISPLAY"):
        import shutil
        if shutil.which("xdotool"):
            try:
                subprocess.run(["xdotool", "windowminimize" if minimize else "windowactivate", window],
                               timeout=3, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception:
                pass


def window_address():
    if os.environ.get("AOBANA_LOG_WINDOW") != "1":
        return
    try:
        sys.stdout.write(f"\033]aobana;{URL}\007")
        sys.stdout.flush()
    except Exception:
        pass


def main():
    if "--open-only" in sys.argv[1:]:
        if server_up() and is_aobana():
            webbrowser.open(URL)
            return 0
        return PORT if "--say-port" in sys.argv[1:] and PORT > 1023 else 3
    window_address()
    if server_up():
        if not is_aobana():
            port_taken_message()
            return PORT_TAKEN_CODE
        webbrowser.open(URL)
        return 0
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.kernel32.SetConsoleTitleW("Aobana")
        except Exception:
            pass
    from aobana.server.update import updater
    after_update = updater.after_update() is not None
    kept_tab = take_kept_tab()
    start = take_start_place()
    os.chdir(HERE)
    minimized = console_minimized()
    opened_for_us = minimized and app_window()
    if minimized:
        terminal_window(True, opened_for_us)
    elif sys.platform == "win32":
        # Aobana.exe opens it minimized; Settings says shown
        terminal_window(False)
    code = 1
    try:
        with subprocess.Popen([console_python(), "-m", "aobana.server.app"], **windows_start_options()) as proc:
            threading.Thread(target=wait_and_open,
                             kwargs={"proc": proc, "after_update": after_update, "kept_tab": kept_tab, "start": start},
                             daemon=True).start()
            try:
                code = proc.wait()
            except BaseException:
                proc.kill()
                raise
    except KeyboardInterrupt:
        # Ctrl+C is the way out the window names: no traceback, the exit code Python gives one
        code = CTRL_C_CODE
    finally:
        if minimized and code not in (0, 75, CTRL_C_CODE):
            terminal_window(False, opened_for_us)
    return code


if __name__ == "__main__":
    sys.exit(main())
