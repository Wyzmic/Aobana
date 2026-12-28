#!/bin/bash
HERE="$(dirname "$(readlink -f "$0")")"
PY="$HERE/app/python/bin/python3"
SELF="${APPIMAGE:-$HERE/aobana}"
cd "$HERE/app" || exit 1

"$PY" -m aobana --open-only && exit 0

# A desktop started from the text console (startx, sway) hands that console on to its programs: nothing shows there
console=
case "$(readlink "/proc/$$/fd/1" 2>/dev/null)" in
    /dev/tty[0-9]*) [ -n "$DISPLAY$WAYLAND_DISPLAY" ] && console=1 ;;
esac
if { [ -t 1 ] && [ -z "$console" ]; } || [ -n "$AOBANA_NO_TERMINAL" ]; then
    parent="$(ps -o comm= -p "$PPID" 2>/dev/null)"
    parent="${parent##*/}"
    case "${parent#-}" in
        bash|zsh|fish|sh|dash|ksh|mksh|tcsh|csh|nu|xonsh) ;;
        *) export AOBANA_APP_WINDOW=1; OWN_WINDOW=1 ;;
    esac
    [ -n "$OWN_WINDOW" ] || exec "$PY" -m aobana
    "$PY" -m aobana
    code=$?
    case "$code" in
        0|75|129|130|137|143) ;;
        *) if [ -t 0 ]; then
               printf '\nAobana stopped (exit code %s). Press Enter to close this window.\n' "$code"
               read -r _
           fi ;;
    esac
    exit "$code"
fi

# A window of its own. 0: closed. 129 to 143: stopped by a signal. Anything else: it could not open or
# broke as it started, and Aobana starts in a terminal. After a minute it was in use and ended by force: that is all
if [ -n "$DISPLAY" ]; then
    "$PY" "$HERE/window.py"
    code=$?
    case "$code" in
        0|129|130|137|143) exit "$code" ;;
    esac
    [ "$SECONDS" -lt 60 ] || exit "$code"
fi

export AOBANA_NO_TERMINAL=1
# Started with --appimage-extract-and-run, as where FUSE does not work: the one in the new terminal the same way
if [ -n "$APPIMAGE" ] && command -v mountpoint >/dev/null 2>&1 && ! mountpoint -q "$HERE"; then
    export APPIMAGE_EXTRACT_AND_RUN=1
fi
# A terminal needs a display to open in; without one, exec would fail and Aobana would never start.
[ -n "$DISPLAY$WAYLAND_DISPLAY" ] && for t in x-terminal-emulator ptyxis gnome-terminal konsole xfce4-terminal mate-terminal kitty alacritty wezterm foot xterm; do
    command -v "$t" >/dev/null 2>&1 || continue
    case "$t" in
        ptyxis)          exec "$t" --new-window -- "$SELF" ;;
        gnome-terminal)  exec "$t" -- "$SELF" ;;
        xfce4-terminal)  exec "$t" -x "$SELF" ;;
        mate-terminal)   exec "$t" -x "$SELF" ;;
        wezterm)         exec "$t" start -- "$SELF" ;;
        kitty|foot)      exec "$t" "$SELF" ;;
        *)               exec "$t" -e "$SELF" ;;
    esac
done
exec "$PY" -m aobana
