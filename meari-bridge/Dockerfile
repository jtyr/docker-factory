# syntax=docker/dockerfile:1

# Meari camera bridge (ieGeek Cam / CloudEdge battery cameras) for Frigate: runs
# the coordinator from saidtezel/hass-cloudedge-meari without Home Assistant and
# serves the camera as MPEG-TS on a fixed loopback port (see bridge.py). Runs as a
# native sidecar in the Frigate pod, so go2rtc reads it over localhost.
#
# Nothing runs under emulation: Python wheels are fetched for the target platform
# on the build host, ffmpeg is a static binary copied from an image of the target
# platform, and the final stage only copies files onto the Python base. The only
# exception is the check of the modules, which needs emulation if the target
# platform is different.

ARG PYTHON_IMAGE=python:3.15-slim-bookworm
# Same ffmpeg major as Frigate 0.18; the coordinator pipes Annex-B + AAC through it
# into MPEG-TS.
ARG FFMPEG_IMAGE=mwader/static-ffmpeg:9.0.2
# The integration has no tags; pin the commit (MIT).
ARG MEARI_REPO=https://github.com/saidtezel/hass-cloudedge-meari.git
ARG MEARI_REF=4f52459653aa65d246f5d7421fbab8bac0a4af26

FROM ${FFMPEG_IMAGE} AS ffmpeg

# ---- Integration source: only the runtime modules and the HA-stub bootstrap ----
FROM --platform=$BUILDPLATFORM alpine/git:v2.54.1 AS src
ARG MEARI_REPO
ARG MEARI_REF
RUN git init -q /src \
 && cd /src \
 && git fetch -q --depth 1 "${MEARI_REPO}" "${MEARI_REF}" \
 && git checkout -q FETCH_HEAD \
 && mkdir -p /app/meari/debug_tools \
 && cp -r custom_components LICENSE requirements.txt /app/meari/ \
 && cp debug_tools/__init__.py debug_tools/bootstrap.py debug_tools/common.py \
       debug_tools/devices.py /app/meari/debug_tools/

# ---- Target-platform wheels, resolved on the build host ----
FROM --platform=$BUILDPLATFORM ${PYTHON_IMAGE} AS deps
ARG TARGETARCH
COPY --from=src /app/meari/requirements.txt /tmp/requirements.txt
RUN case "${TARGETARCH}" in \
      arm64) plat=manylinux2014_aarch64 ;; \
      amd64) plat=manylinux2014_x86_64 ;; \
      *) echo "unsupported TARGETARCH ${TARGETARCH}" >&2; exit 1 ;; \
    esac \
 && pip install --no-cache-dir --only-binary=:all: \
      --platform "${plat}" --implementation cp \
      --python-version "$(python3 -c 'import platform; print(platform.python_version())')" \
      --target /deps -r /tmp/requirements.txt

# ---- Runtime ----
FROM ${PYTHON_IMAGE}
COPY --from=ffmpeg /ffmpeg /usr/local/bin/ffmpeg
COPY --from=deps /deps /app/deps
COPY --from=src /app/meari /app/meari
COPY bridge.py /app/bridge.py
ENV PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/deps \
    HOME=/tmp
USER 65534:65534
# Fail the build if the modules can't be loaded (e.g. after a Python update)
RUN ["python3", "-c", "import sys; sys.path.insert(0, '/app/meari'); from debug_tools.bootstrap import _bootstrap_integration_modules as load; load()"]
EXPOSE 8099
ENTRYPOINT ["python3", "/app/bridge.py"]
