# syntax=docker/dockerfile:1

# Frigate + Mesa Teflon delegate (rocket driver) for the RK3588 mainline NPU, with
# go2rtc swapped for the bhamiltoncx fork that fixes Google Nest WebRTC streams.
#
# The stock Frigate image installs mesa-teflon-delegate 25.0.7 from bookworm-backports,
# which predates the RK3588 "rocket" gallium driver (added in Mesa 25.3), so it cannot
# drive /dev/accel. This image builds a rocket-capable libteflon.so on
# Frigate's own Debian bookworm base (matching glibc/libstdc++ so the ABI lines up) and
# overwrites /usr/lib/teflon/libteflon.so - the path Frigate's `teflon_tfl` detector
# dlopen()s.
#
# Both binaries are cross-compiled on the native build platform, so no QEMU/binfmt is
# needed and the final stage only copies files onto the arm64 Frigate image.
#
# It also raises the web UI's "<camera> has high FFmpeg CPU usage" warning from a
# hard-coded 20% (of one core) to FFMPEG_CPU_WARN; there is no config option for it.
# 0.4.1 renames every JS/CSS asset so cached 0.4.0/stock chunks are never mixed in.

# Frigate 0.18.2 bundles go2rtc v1.9.14, the same upstream base the fork carries its
# patches on, so the swap is like-for-like.
ARG FRIGATE_IMAGE=ghcr.io/blakeblackshear/frigate:0.18.2

# rocket needs Mesa >= 25.3; >= 26.1.5 for the rkt_buffer_map mmap leak fix (MR !41887)
# that crashed the detector under sustained inference. 26.2.6 also carries later rocket
# fixes (ADD requantisation, input-channel padding, a wrong assert in the ADD fuse path).
ARG MESA_TAG=mesa-26.2.6

# The fork has no tags; pin the commit. It adds, gated on `nest/webrtc` sources:
# 2 s PLI+FIR keyframe requests, SPS/PPS in the RTSP SDP (so ffmpeg knows the frame
# size at DESCRIBE instead of waiting ~40 s for an in-band SPS), per-stream session
# keep-alive (no 5 min drops), SDM quota throttling and H.264 packet-loss recovery.
# See https://github.com/bhamiltoncx/go2rtc#readme and upstream PRs #2491-#2496.
ARG GO2RTC_REPO=https://github.com/bhamiltoncx/go2rtc.git
ARG GO2RTC_REF=4a9f51f5187dc39b424be54213f96c5ceb3a4ed3

# Percent of one CPU core at which the web UI flags a camera's ffmpeg process. Frigate
# hard-codes 20 in the bundled JS, which a 1080p Nest stream decoded in software on the
# RK3588 exceeds permanently (~37%) - noise on an 8-core node.
ARG FFMPEG_CPU_WARN=50

# Stock Frigate, used both as the final base and as the source of the web UI to patch.
FROM ${FRIGATE_IMAGE} AS frigate

# ---- Stage 1: cross-build libteflon.so with the rocket driver on the Frigate base ----
FROM --platform=$BUILDPLATFORM debian:bookworm AS teflon-build
ARG MESA_TAG
ARG TARGETARCH

# Host tools are native; the only target library rocket needs is libdrm. meson >= 1.4
# comes from bookworm-backports (bookworm itself has 1.0).
RUN case "${TARGETARCH}" in \
      arm64) echo aarch64-linux-gnu > /triplet ;; \
      *) echo "unsupported TARGETARCH ${TARGETARCH}" >&2; exit 1 ;; \
    esac \
 && dpkg --add-architecture "${TARGETARCH}" \
 && echo 'deb http://deb.debian.org/debian bookworm-backports main' \
      > /etc/apt/sources.list.d/backports.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends \
      build-essential "crossbuild-essential-${TARGETARCH}" ca-certificates git \
      meson/bookworm-backports ninja-build pkg-config bison flex \
      python3-mako python3-yaml python3-pycparser python3-packaging \
      "libdrm-dev:${TARGETARCH}" \
 && rm -rf /var/lib/apt/lists/*

RUN T="$(cat /triplet)" && cat > /cross.ini <<EOT
[binaries]
c = '${T}-gcc'
cpp = '${T}-g++'
ar = '${T}-ar'
strip = '${T}-strip'
pkg-config = 'pkg-config'

[properties]
pkg_config_libdir = ['/usr/lib/${T}/pkgconfig', '/usr/share/pkgconfig']

[host_machine]
system = 'linux'
cpu_family = 'aarch64'
cpu = 'aarch64'
endian = 'little'
EOT

# Build only the rocket gallium driver + the teflon frontend; everything that would
# pull in more target libraries (GL/EGL/GBM, LLVM, X11/Wayland) is switched off.
RUN git clone --depth 1 -b "${MESA_TAG}" \
      https://gitlab.freedesktop.org/mesa/mesa.git /tmp/mesa \
 && cd /tmp/mesa \
 && meson setup build --cross-file /cross.ini \
      -Dbuildtype=release \
      -Dgallium-drivers=rocket \
      -Dvulkan-drivers= \
      -Dteflon=true \
      -Dplatforms= \
      -Dglx=disabled \
      -Degl=disabled \
      -Dgbm=disabled \
      -Dopengl=false \
      -Dgles1=disabled \
      -Dgles2=disabled \
      -Dllvm=disabled \
      -Dvalgrind=disabled \
      -Dlibunwind=disabled \
      -Dzstd=disabled \
      -Dexpat=disabled \
      -Dbuild-tests=false \
 && meson compile -C build \
 && "$(cat /triplet)-strip" --strip-unneeded build/src/gallium/targets/teflon/libteflon.so

# ---- Stage 2: cross-build the go2rtc fork as a static binary ----
FROM --platform=$BUILDPLATFORM golang:1.24 AS go2rtc-build
ARG GO2RTC_REPO
ARG GO2RTC_REF
ARG TARGETARCH
RUN git init -q /src \
 && cd /src \
 && git fetch -q --depth 1 "${GO2RTC_REPO}" "${GO2RTC_REF}" \
 && git checkout -q FETCH_HEAD \
 && CGO_ENABLED=0 GOOS=linux GOARCH="${TARGETARCH}" \
      go build -trimpath -ldflags "-s -w" -o /go2rtc .

# ---- Stage 3: raise the ffmpeg CPU warning threshold in the web UI ----
# Runs natively on copied files (no emulation). The minified variable names change
# with every Frigate release, so the threshold variable is found through the check
# that uses it, and the build fails if that check is not found exactly once rather
# than shipping an unpatched UI.
#
# nginx serves /assets/ with a 1-year browser cache, and ~100 chunks import the
# patched main bundle. Renaming only main (as 0.4.0 did) left browsers running the
# new main next to cached chunks that still import the old one - two copies of the
# app, and a black screen. So every JS/CSS asset gets the WEB_PATCH_ID suffix and
# every reference is rewritten: a browser either has none of the new files cached or
# all of them. Bump WEB_PATCH_ID whenever the patch changes on the same Frigate
# version. The build fails if any old name is still referenced or any reference
# does not resolve to a file.
FROM --platform=$BUILDPLATFORM debian:bookworm-slim AS web-patch
ARG FFMPEG_CPU_WARN
ARG WEB_PATCH_ID=p1
COPY --from=frigate /opt/frigate/web /web
RUN <<'EOT'
set -eu
cd /web/assets
f=$(grep -l 'stats.ffmpegHighCpuUsage' main-*.js)
[ "$(printf '%s\n' "$f" | wc -l)" = 1 ] || { echo "expected one main bundle, got: $f" >&2; exit 1; }
FFMPEG_CPU_WARN="${FFMPEG_CPU_WARN}" perl -0pi -e '
  my @v = /([\w\$]+)\.error&&\w+\.push\(\{text:\w+\("stats\.ffmpegHighCpuUsage"/g;
  die "ffmpeg CPU check found ".scalar(@v)." times\n" unless @v == 1;
  my $n = s/(?<![\w\$])\Q$v[0]\E=\{error:\d+\}/$v[0]={error:$ENV{FFMPEG_CPU_WARN}}/g;
  die "threshold $v[0] defined $n times\n" unless $n == 1;
' "$f"
grep -o "[[:alnum:]_\$]*={error:${FFMPEG_CPU_WARN}}" "$f"

WEB_PATCH_ID="${WEB_PATCH_ID}" perl -e '
  use strict; use warnings;
  my $sfx = "-$ENV{WEB_PATCH_ID}";
  opendir(my $d, ".") or die; my @old = grep { /\.(?:js|css)$/ } readdir $d; closedir $d;
  die "no assets\n" unless @old > 50;
  my %map = map { (my $n = $_) =~ s/\.(js|css)$/$sfx.$1/; ($_ => $n) } @old;
  my $re = join "|", map { quotemeta } sort { length $b <=> length $a } @old;
  rename($_, $map{$_}) or die "rename $_: $!\n" for @old;
  my @files = grep { /\.(?:js|css|html|webmanifest|json)$/ } split /\n/, `find /web -type f`;
  my $total = 0;
  for my $file (@files) {
    open(my $in, "<", $file) or die; local $/; my $c = <$in>; close $in;
    my $n = ($c =~ s/(?<![\w.\-])($re)(?![\w.\-])/$map{$1}/g);
    next unless $n; $total += $n;
    open(my $out, ">", $file) or die; print $out $c; close $out;
  }
  print scalar(@old), " assets renamed, $total references rewritten\n";
  # Nothing may still point at an old name, and every asset reference must exist.
  for my $file (@files) {
    open(my $in, "<", $file) or die; local $/; my $c = <$in>; close $in;
    die "$file still references $1\n" if $c =~ /(?<![\w.\-])($re)(?![\w.\-])/;
    while ($c =~ /["\x27`(](?:\.\/|\/?assets\/)([\w.\-]+\.(?:js|css))["\x27`)]/g) {
      die "$file references missing $1\n" unless -e "/web/assets/$1";
    }
  }
'
EOT

# ---- Stage 4: drop everything onto the stock Frigate image ----
FROM frigate AS frigate-teflon
COPY --from=teflon-build \
     /tmp/mesa/build/src/gallium/targets/teflon/libteflon.so \
     /usr/lib/teflon/libteflon.so
# Frigate supervises the binary on its PATH at this location.
COPY --from=go2rtc-build --chmod=755 /go2rtc /usr/local/go2rtc/bin/go2rtc
COPY --from=web-patch /web /opt/frigate/web
