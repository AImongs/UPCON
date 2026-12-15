#!/usr/bin/env bash
# UPCON.app + 배포 zip(이름은 기존 배포와 같은 규칙).
#   bash packaging/build_macos.sh              Apple 실리콘 → dist/UPCON_<버전>_macOS_AppleSilicon.zip
#   ARCH=x64 bash packaging/build_macos.sh     인텔 Mac(macOS 13 이상) → dist/UPCON_<버전>_macOS_Intel.zip
# 먼저 scripts/build_ffmpeg_macos_arm64.sh(인텔은 ARCH=x64)로 FFmpeg 를, bin/ 에 macOS 용 realesrgan-ncnn-vulkan(겸용)을 준비한다.
# Apple 실리콘 Mac 에서 인텔용을 만들 때는 Rosetta 가 필요하다.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
ARCH="${ARCH:-arm64}"
case "$ARCH" in
  arm64) PY="cpython-3.12-macos-aarch64"; MACHO="arm64"; LABEL="AppleSilicon"; QT="PySide6>=6.11,<7" ;;
  # Qt 6.12 는 macOS 14.4 이상에서만 된다 — 오래된 인텔 Mac 을 위해 macOS 13 부터 되는 6.11 로 묶는다.
  x64)   PY="cpython-3.12-macos-x86_64";  MACHO="x86_64"; LABEL="Intel"; QT="PySide6>=6.11,<6.12" ;;
  *) echo "ARCH 는 arm64 또는 x64 여야 합니다: $ARCH" >&2; exit 1 ;;
esac
UV="$(command -v uv || echo "$HOME/.local/bin/uv")"
VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' upcon/version.py)"
OUT="$ROOT/dist-macos-$VERSION-$ARCH"
WORK="$ROOT/build/macos-$ARCH"
for f in "bin-macos-$ARCH/ffmpeg" "bin-macos-$ARCH/ffprobe" bin/realesrgan-ncnn-vulkan models/realesr-animevideov3-x2.bin; do
  [ -f "$f" ] || { echo "없음: $f" >&2; exit 1; }
done
if [ "$ARCH" = "x64" ] && [ "$(uname -m)" = "arm64" ]; then
  # /usr/bin/lipo 등 xcrun 대리 실행 파일은 인텔 모드에서 실패한다 → 명령줄 도구의 실제 실행 파일을 PATH 앞에
  CLT="$(xcode-select -p 2>/dev/null || echo /Library/Developer/CommandLineTools)/usr/bin"
  mkdir -p "$WORK/tools"
  for t in lipo install_name_tool otool strip; do [ -x "$CLT/$t" ] && ln -sf "$CLT/$t" "$WORK/tools/$t"; done
  PATH="$WORK/tools:$PATH"; export PATH
fi
"$UV" run --no-project -p "$PY" --with "$QT" --with-requirements requirements.txt --with "pyinstaller>=6.22" \
  python -m PyInstaller packaging/upcon_macos.spec --noconfirm --distpath "$OUT" --workpath "$WORK"
APP="$OUT/UPCON.app"
bad=""
while IFS= read -r -d '' f; do
  archs="$(lipo -archs "$f" 2>/dev/null)" || continue
  [[ " $archs " == *" $MACHO "* ]] || bad+="$f: $archs"$'\n'
done < <(find "$APP" -type f -print0)
[ -z "$bad" ] || { echo "${MACHO} 로 실행할 수 없는 파일:" >&2; echo "$bad" >&2; exit 1; }
codesign --verify --deep --strict "$APP"
mkdir -p dist
ZIP="dist/UPCON_${VERSION}_macOS_${LABEL}.zip"
rm -f "$ZIP"
ditto -c -k --sequesterRsrc --keepParent "$APP" "$ZIP"
echo "완료: $ZIP ($(stat -f %z "$ZIP") bytes, sha256 $(shasum -a 256 "$ZIP" | cut -c1-12)…)"
