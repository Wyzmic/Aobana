#!/data/data/com.termux/files/usr/bin/bash
# 露草 / Aobana on Android: install or update, in one command, from Termux.
#
#   curl -fsSL https://raw.githubusercontent.com/Wyzmic/Aobana/main/termux/install.sh | bash
#
#   AOBANA_DIR=<folder>   where Aobana goes (default /storage/emulated/0/Aobana)
#   AOBANA_SRC=<folder>   take the files from this copy of the repository instead of downloading
set -e

AOBANA_DIR="${AOBANA_DIR:-/storage/emulated/0/Aobana}"
TARBALL="https://codeload.github.com/Wyzmic/Aobana/tar.gz/refs/heads/main"
DISTRO="aobana"
PHONE_FILES="aobana requirements.txt constraints.txt LICENSE THIRD_PARTY_NOTICES.md CHANGELOG.md data/ruby static"
OLD_ROOT_FILES="app.py"
PREFIX="${PREFIX:-/data/data/com.termux/files/usr}"

say() { printf '\n== %s\n' "$1"; }

say "Storage permission"
if [ ! -d "$HOME/storage/shared" ]; then
    termux-setup-storage
    for _ in $(seq 1 60); do [ -d "$HOME/storage/shared" ] && break; sleep 1; done
fi
if [ ! -w /storage/emulated/0 ]; then
    echo "Termux cannot write to shared storage. Allow the storage permission and run this again."
    exit 1
fi

say "Termux packages"
pkg update -y
pkg install -y proot-distro curl tar

say "Ubuntu for Aobana (proot-distro container: $DISTRO)"
PD_DIR="$PREFIX/var/lib/proot-distro"
if [ -d "$PD_DIR/containers/$DISTRO/rootfs" ] || [ -d "$PD_DIR/installed-rootfs/$DISTRO" ]; then
    echo "already installed"
else
    proot-distro install --name "$DISTRO" ubuntu:26.04
fi

say "Aobana -> $AOBANA_DIR"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
if [ -n "$AOBANA_SRC" ]; then
    SRC="$AOBANA_SRC"
else
    curl -fsSL "$TARBALL" | tar -xz -C "$WORK"
    SRC="$(find "$WORK" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
fi
for f in $PHONE_FILES; do
    if [ ! -e "$SRC/$f" ]; then
        echo "$f is missing from the download; nothing was changed."
        exit 1
    fi
done
mkdir -p "$AOBANA_DIR"
for f in $PHONE_FILES; do
    rm -rf "${AOBANA_DIR:?}/$f"
    mkdir -p "$(dirname "$AOBANA_DIR/$f")"
    cp -r "$SRC/$f" "$AOBANA_DIR/$f"
done
for f in $OLD_ROOT_FILES; do rm -rf "${AOBANA_DIR:?}/$f"; done
for name in Subtitles Books Manga Audiobooks Custom; do
    if [ ! -e "$AOBANA_DIR/content/$name" ]; then
        mkdir -p "$AOBANA_DIR/content/$name" && echo "made content/$name"
    fi
done

say "Python and the pinned packages, inside Ubuntu"
proot-distro login "$DISTRO" -- env DEBIAN_FRONTEND=noninteractive \
    bash -c 'apt-get update && apt-get install -y python3 python3-pip'
proot-distro login "$DISTRO" -- pip3 install --break-system-packages --no-cache-dir \
    -r "$AOBANA_DIR/requirements.txt" -c "$AOBANA_DIR/constraints.txt"

say "ffmpeg, inside Ubuntu"
FFMPEG_BUILD="ffmpeg-n9.1-7-gb19b76de55"
case "$(uname -m)" in
    aarch64) FFMPEG_FOR="linuxarm64"; FFMPEG_SHA256="73e935cda863b75a3b6d7ff9e4ce69c6a07620de345f6bca4d4a1052ae011f34" ;;
    x86_64) FFMPEG_FOR="linux64"; FFMPEG_SHA256="bf268ec74d429d326b1aabcce78012d463f383ada0a2d1c438f9343a753cb1d6" ;;
    *) FFMPEG_FOR="" ;;
esac
has_ffmpeg() {
    proot-distro login "$DISTRO" -- /usr/local/bin/ffmpeg -version </dev/null 2>/dev/null | grep "^ffmpeg version ${FFMPEG_BUILD#ffmpeg-}" >/dev/null
}
get_ffmpeg() {
    [ -n "$FFMPEG_FOR" ] || return 1
    curl -fsSL -o "$WORK/ffmpeg.tar.xz" \
        "https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-11-30-12-45/$FFMPEG_BUILD-$FFMPEG_FOR-lgpl-9.1.tar.xz" || return 1
    [ "$(sha256sum "$WORK/ffmpeg.tar.xz" | cut -d ' ' -f 1)" = "$FFMPEG_SHA256" ] || return 1
    proot-distro login "$DISTRO" -- python3 -c '
import os, shutil, subprocess, sys, tarfile
new = "/usr/local/bin/ffmpeg.new"
try:
    with tarfile.open(fileobj=sys.stdin.buffer, mode="r|xz") as tf:
        for one in tf:
            if one.name.endswith("/bin/ffmpeg"):
                with open(new, "wb") as out:
                    shutil.copyfileobj(tf.extractfile(one), out)
                break
    os.chmod(new, 0o755)
    subprocess.run([new, "-version"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, check=True)
    os.replace(new, "/usr/local/bin/ffmpeg")
except Exception as e:
    if os.path.exists(new):
        os.remove(new)
    sys.exit(str(e))
' < "$WORK/ffmpeg.tar.xz" || return 1
    rm -f "$WORK/ffmpeg.tar.xz"
    has_ffmpeg
}
if has_ffmpeg; then
    echo "ffmpeg is there."
elif get_ffmpeg; then
    echo "ffmpeg is installed."
else
    echo "ffmpeg could not be installed. Aobana works without it, except for copying an audiobook's audio,"
    echo "pausing between its sentences and exporting with audio. Run this command again to try once more."
fi

say "Home-screen shortcut (Termux:Widget)"
mkdir -p "$HOME/.shortcuts"
# As it is written between double quotes in the shortcut, then as sed's new text (& is "what was found")
dir_line="$(printf '%s' "$AOBANA_DIR" | sed -e 's/[\\"$`}]/\\&/g' -e 's/[\\&|]/\\&/g')"
sed "s|^AOBANA_DIR=.*|AOBANA_DIR=\"\${AOBANA_DIR:-$dir_line}\"|" \
    "$SRC/termux/aobana-shortcut.sh" > "$HOME/.shortcuts/.Aobana.new"
chmod +x "$HOME/.shortcuts/.Aobana.new"
mv -f "$HOME/.shortcuts/.Aobana.new" "$HOME/.shortcuts/Aobana"

cat <<EOF

Aobana is installed.

  1. Put the index in $AOBANA_DIR/data/db: copy subs.db, epub.db, manga.db, audio.db and
     custom.db from a PC (fastest), or put subtitles in content/Subtitles, books in content/Books,
     manga in content/Manga, audiobooks with their audio in content/Audiobooks and your own .txt
     and .md files in content/Custom there and press "Index library" in the Library tab (slow
     on a phone). Audiobooks and Custom are off until you turn them on in Settings, under Media.
  2. Add the Termux:Widget widget to your home screen and tap "Aobana".
     It opens in your default browser. For Yomitan, pick Firefox or Edge in Settings, under
     Advanced, at "Browser to open".
  3. To quit, press the ✕ at the right of Aobana's top bar and "Quit Aobana": the server stops
     and Termux closes. Ctrl-C in Termux, or closing its session, stops the server too.

Update: run the same command again.
Uninstall: curl -fsSL https://raw.githubusercontent.com/Wyzmic/Aobana/main/termux/uninstall.sh | bash
EOF
