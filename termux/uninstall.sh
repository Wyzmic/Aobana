#!/data/data/com.termux/files/usr/bin/bash
# 露草 / Aobana on Android: uninstall, in one command, from Termux.
#
#   curl -fsSL https://raw.githubusercontent.com/Wyzmic/Aobana/main/termux/uninstall.sh | bash
#
#   AOBANA_DIR=<folder>   the folder install.sh used (default /storage/emulated/0/Aobana)
AOBANA_DIR="${AOBANA_DIR:-/storage/emulated/0/Aobana}"
DISTRO="aobana"
PREFIX="${PREFIX:-/data/data/com.termux/files/usr}"
PD_DIR="$PREFIX/var/lib/proot-distro"
PHONE_FILES="aobana requirements.txt constraints.txt LICENSE THIRD_PARTY_NOTICES.md CHANGELOG.md data/ruby static"
OLD_ROOT_FILES="app.py"

say() { printf '\n== %s\n' "$1"; }

say "Stopping Aobana"
PORT="$AOBANA_PORT"
CONFIG="$AOBANA_DIR/data/config.json"
if [ -z "$PORT" ] && [ -f "$CONFIG" ]; then
    PORT=$(sed -n 's/.*"port"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$CONFIG" | head -n 1)
fi
PORT="${PORT:-5000}"
# What runs in Aobana's Ubuntu. proot-distro replaces itself with proot, so the command line names the
# container's folder and no longer "proot-distro login"; the server inside it is named too.
running() { pgrep -f "/([c]ontainers/$DISTRO/rootfs|[i]nstalled-rootfs/$DISTRO)|-m [a]obana\.server\.app" 2>/dev/null; }
if [ -n "$(running)" ]; then
    # Asked to quit as the page's ✕ does, so a save under way ends; what is still there is stopped
    curl -fsS -m 3 -X POST -H 'X-Aobana: 1' -H 'Content-Type: application/json' -d '{}' \
        "http://127.0.0.1:$PORT/api/quit" >/dev/null 2>&1
    for _ in $(seq 1 10); do [ -z "$(running)" ] && break; sleep 0.5; done
    for sig in TERM KILL; do
        pids="$(running)"
        [ -z "$pids" ] && break
        kill -s "$sig" $pids 2>/dev/null
        sleep 1
    done
fi
if [ -n "$(running)" ]; then
    echo "Aobana could not be stopped: close Termux after this."
else
    echo "done"
fi

say "Aobana's Ubuntu"
if [ -d "$PD_DIR/containers/$DISTRO/rootfs" ] && command -v proot-distro >/dev/null; then
    proot-distro remove "$DISTRO"
fi
for d in "$PD_DIR/containers/$DISTRO" "$PD_DIR/installed-rootfs/$DISTRO"; do
    if [ -e "$d" ]; then
        chmod -R u+rwx "$d" 2>/dev/null
        rm -rf "$d"
    fi
done
echo "removed"

say "Home-screen shortcut"
rm -f "$HOME/.shortcuts/Aobana"
echo "removed"

say "App files in $AOBANA_DIR"
if [ -d "$AOBANA_DIR" ]; then
    for f in $PHONE_FILES $OLD_ROOT_FILES; do rm -rf "${AOBANA_DIR:?}/$f"; done
    rmdir "$AOBANA_DIR/data" 2>/dev/null
    for name in Subtitles Books Manga Audiobooks Custom; do rmdir "$AOBANA_DIR/content/$name" 2>/dev/null; done
    rmdir "$AOBANA_DIR/content" 2>/dev/null
    if rmdir "$AOBANA_DIR" 2>/dev/null; then
        echo "removed (nothing of yours was in it, so the folder went too)"
    else
        echo "removed; kept: $(ls -A "$AOBANA_DIR" | tr '\n' ' ')"
    fi
else
    echo "not there"
fi

say "proot-distro"
others="$(ls -A "$PD_DIR/containers" "$PD_DIR/installed-rootfs" 2>/dev/null | grep -v -e '^$' -e ':$')"
if [ -z "$others" ]; then
    rm -rf "$PD_DIR"
    if dpkg -s proot-distro >/dev/null 2>&1; then
        pkg uninstall -y proot-distro
    fi
    apt-get autoremove -y
else
    echo "kept: other containers use it ($(echo $others))"
fi

cat <<EOF

Aobana is uninstalled.
Your databases, media, settings, reading places, bookmarks and notes in $AOBANA_DIR
(if there were any) were kept; delete them with a file manager if you no longer want them.
EOF
