#!/bin/bash
# Builds the command-line tools FableGear.app carries inside itself: ffmpeg, ffprobe and fpcalc.
#
# Why build them: a self-contained app cannot rely on Homebrew, and Homebrew's ffmpeg is a GPL
# build (x264, x265) that a proprietary app must not ship. This builds LGPL-only FFmpeg, limited
# to the audio formats FableGear handles, with LAME (LGPL) as the only external library, and
# Chromaprint's fpcalc on top of it. Nothing here links against anything outside the system.
#
# Sources are pinned by SHA-256. To change a version: update its URL and checksum below, then
# run this script and dev/packaging/smoke_test_app.sh.
#
# Usage:  bash dev/packaging/build_tools.sh [output-dir]     (default: build/tools)
# Output: <output-dir>/bin/{ffmpeg,ffprobe,fpcalc}
#         <output-dir>/licenses/   licence texts and SOURCES.txt (what was built, from where, how)

set -euo pipefail

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
OUT="${1:-$REPO/build/tools}"
mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd)"
JOBS="${JOBS:-$( (sysctl -n hw.ncpu || nproc) 2>/dev/null | head -n 1)}"

FFMPEG_URL="https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz"
FFMPEG_SHA="1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433"
LAME_URL="https://downloads.sourceforge.net/project/lame/lame/3.100/lame-3.100.tar.gz"
LAME_SHA="ddfe36cab873794038ae2c1210557ad34857a4b6bdc515785d1da9e175b1da1e"
CHROMAPRINT_URL="https://github.com/acoustid/chromaprint/releases/download/v1.6.2/chromaprint-1.6.2.tar.gz"
CHROMAPRINT_SHA="d54ada62c16b2db396d3251ec54fc7a58909c163131a1cfcf7fa6407dbc14360"

# Everything FableGear reads, writes or measures. Anything not listed is left out of the build:
# that keeps video codecs (and their patent questions) out of a music tool.
DECODERS="mp3,mp3float,mp2,mp2float,flac,alac,aac,aac_latm,vorbis,opus,wavpack,pcm_*,mjpeg,png"
ENCODERS="libmp3lame,flac,pcm_*,wrapped_avframe,rawvideo"
DEMUXERS="mp3,flac,wav,w64,aiff,mov,ogg,aac,caf,wv,pcm_*"
MUXERS="mp3,flac,wav,aiff,null,pcm_*"
PARSERS="mpegaudio,flac,aac,aac_latm,vorbis,opus,mjpeg,png"
FILTERS="loudnorm,volume,aresample,aformat,anull,null,format,scale,abuffer,abuffersink,buffer,buffersink"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
DEPS="$WORK/deps"
mkdir -p "$DEPS" "$OUT/bin" "$OUT/licenses"

OS="$(uname -s)"
if [ "$OS" = "Darwin" ]; then
  # Match LSMinimumSystemVersion in FableGear.spec.
  export MACOSX_DEPLOYMENT_TARGET=12.0
  FFT_LIB=vdsp
else
  FFT_LIB=kissfft   # Linux is only for trying this script out; the app ships the macOS build.
fi

sha256() { if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1"; else sha256sum "$1"; fi | cut -d' ' -f1; }

fetch() {  # fetch <url> <sha256> -> extracts into $WORK/<name>, prints nothing
  local url="$1" want="$2" file="$WORK/${1##*/}"
  curl -fsSL --retry 3 -o "$file" "$url"
  local got; got="$(sha256 "$file")"
  if [ "$got" != "$want" ]; then
    echo "Checksum mismatch for $url" >&2
    echo "  expected $want" >&2
    echo "  got      $got" >&2
    exit 1
  fi
  tar -xf "$file" -C "$WORK"
}

echo "== LAME"
fetch "$LAME_URL" "$LAME_SHA"
(
  cd "$WORK/lame-3.100"
  ./configure --prefix="$DEPS" --disable-shared --enable-static --disable-frontend \
    --disable-dependency-tracking >/dev/null
  make -j"$JOBS" >/dev/null
  make install >/dev/null
)

echo "== FFmpeg"
fetch "$FFMPEG_URL" "$FFMPEG_SHA"
FFMPEG_FLAGS=(
  --disable-autodetect --disable-everything
  --disable-shared --enable-static
  --disable-doc --disable-debug --disable-ffplay
  --disable-network --disable-avdevice
  --enable-zlib --enable-libmp3lame
  --enable-protocol=file,pipe
  --enable-decoder="$DECODERS" --enable-encoder="$ENCODERS"
  --enable-demuxer="$DEMUXERS" --enable-muxer="$MUXERS"
  --enable-parser="$PARSERS" --enable-filter="$FILTERS"
)
(
  cd "$WORK/ffmpeg-9.1"
  ./configure --prefix="$DEPS" "${FFMPEG_FLAGS[@]}" \
    --extra-cflags="-I$DEPS/include" --extra-ldflags="-L$DEPS/lib" >/dev/null
  make -j"$JOBS" >/dev/null
  make install >/dev/null
)

echo "== Chromaprint (fpcalc)"
fetch "$CHROMAPRINT_URL" "$CHROMAPRINT_SHA"
(
  mkdir "$WORK/chromaprint-build"
  cd "$WORK/chromaprint-build"
  cmake "$WORK/chromaprint-1.6.2" \
    -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DBUILD_TOOLS=ON -DBUILD_TESTS=OFF \
    -DFFT_LIB="$FFT_LIB" -DFFMPEG_ROOT="$DEPS" \
    -DCMAKE_C_STANDARD_LIBRARIES="-L$DEPS/lib -lmp3lame -lz -lm" \
    -DCMAKE_CXX_STANDARD_LIBRARIES="-L$DEPS/lib -lmp3lame -lz -lm" >/dev/null
  make -j"$JOBS" >/dev/null
)

cp "$DEPS/bin/ffmpeg" "$DEPS/bin/ffprobe" "$WORK/chromaprint-build/src/cmd/fpcalc" "$OUT/bin/"
strip "$OUT/bin/ffmpeg" "$OUT/bin/ffprobe" "$OUT/bin/fpcalc" 2>/dev/null || true

cp "$WORK/ffmpeg-9.1/COPYING.LGPLv2.1" "$OUT/licenses/FFmpeg-LGPL-2.1.txt"
cp "$WORK/lame-3.100/COPYING" "$OUT/licenses/LAME-LGPL.txt"
cp "$WORK/chromaprint-1.6.2/LICENSE.md" "$OUT/licenses/Chromaprint-LICENSE.md"
cat > "$OUT/licenses/SOURCES.txt" <<EOF
FableGear includes these separately licensed command-line tools, built from unmodified sources.

ffmpeg, ffprobe -- FFmpeg 9.1, LGPL 2.1 or later
  $FFMPEG_URL
  sha256 $FFMPEG_SHA
  configure ${FFMPEG_FLAGS[*]}

libmp3lame (linked into ffmpeg, ffprobe and fpcalc) -- LAME 3.100, LGPL 2 or later
  $LAME_URL
  sha256 $LAME_SHA
  configure --disable-shared --enable-static --disable-frontend

fpcalc -- Chromaprint 1.6.2, MIT and LGPL 2.1 or later (see Chromaprint-LICENSE.md)
  $CHROMAPRINT_URL
  sha256 $CHROMAPRINT_SHA
  cmake -DBUILD_SHARED_LIBS=OFF -DBUILD_TOOLS=ON -DFFT_LIB=$FFT_LIB

The build script is dev/packaging/build_tools.sh in the FableGear repository.
EOF

echo "== Checks"
ff="$OUT/bin/ffmpeg"
config="$("$ff" -hide_banner -version | grep '^configuration:')"
case "$config" in
  *--enable-gpl*|*--enable-nonfree*|*--enable-version3*)
    echo "FAIL: ffmpeg was built with a licence option FableGear must not ship: $config" >&2; exit 1 ;;
esac
need() {  # need <listing-flag> <name>...
  local flag="$1" listing; shift
  listing="$("$ff" -hide_banner "$flag" 2>/dev/null)"
  for name in "$@"; do
    echo "$listing" | grep -Eq "^ *[A-Z.|]+ +$name( |$)" || { echo "FAIL: ffmpeg $flag lacks $name" >&2; exit 1; }
  done
}
need -decoders mp3 flac alac aac vorbis opus pcm_s16le pcm_s24be mjpeg png
need -encoders libmp3lame flac pcm_s16le pcm_s16be pcm_s24le pcm_s24be pcm_s32le pcm_f32le
need -filters loudnorm volume aresample
"$OUT/bin/ffprobe" -hide_banner -version >/dev/null
"$OUT/bin/fpcalc" -version >/dev/null
if [ "$OS" = "Darwin" ]; then
  # Only libraries that ship with macOS may be linked: nothing from Homebrew or the build machine.
  for tool in ffmpeg ffprobe fpcalc; do
    foreign="$(otool -L "$OUT/bin/$tool" | tail -n +2 | awk '{print $1}' | grep -Ev '^(/usr/lib/|/System/Library/)' || true)"
    [ -z "$foreign" ] || { echo "FAIL: $tool links outside the system: $foreign" >&2; exit 1; }
  done
fi

echo "Done: $OUT/bin ($(du -sm "$OUT/bin" | cut -f1) MB)"
