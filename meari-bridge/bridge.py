#!/usr/bin/env python3
"""Run one Meari (ieGeek Cam / CloudEdge) battery camera as a local MPEG-TS source.

This drives the coordinator from saidtezel/hass-cloudedge-meari outside Home
Assistant, the same way that project's debug.py does: log in, select the device,
stub `hass`, start the coordinator. The coordinator does the real work - it
listens for the camera's motion events over Meari's MQTT, wakes the camera,
streams for MEARI_MOTION_TIMEOUT seconds after the last motion, redials when the
camera ends a live session (~2 min on the ieGeek S5), and otherwise serves the
last keyframe at 2 fps so consumers keep receiving frames.

Its stream server binds a random loopback port, so this script also listens on a
fixed port (BRIDGE_PORT) and forwards each connection to whatever that port is
at the time. go2rtc in the same pod reads http://127.0.0.1:BRIDGE_PORT/.

Opening the camera in Frigate does not reach this bridge: go2rtc holds a single
connection for Frigate's ffmpeg and fans out to viewers itself. So when
GO2RTC_STREAM is set, the bridge polls go2rtc's API and treats any consumer that
is not an ffmpeg process as a viewer: the first one wakes the camera (one cloud
call), and the live window is then stretched locally while anyone watches, so
the camera sleeps again WAKE_HOLD seconds after the last viewer leaves.

Configuration (environment):
  MEARI_EMAIL, MEARI_PASSWORD   account the camera is shared to (required)
  MEARI_COUNTRY_CODE            account country, e.g. GB (default FR)
  MEARI_PHONE_CODE              account phone code, e.g. 44 (default 33)
  MEARI_PROFILE                 app profile (default iegeek)
  MEARI_DEVICE_ID or MEARI_SN   which camera (required, one of)
  MEARI_MOTION_TIMEOUT          live seconds after the last motion, 10-600 (default 120)
  MEARI_QUALITY                 AUTO, SD, HD, QHD or a profile id (default QHD)
  BRIDGE_PORT                   fixed local port (default 8099)
  GO2RTC_STREAM                 go2rtc stream to watch for viewers (unset: off)
  GO2RTC_API                    go2rtc API base (default http://127.0.0.1:1984)
  WAKE_HOLD                     seconds to stay live after the last viewer (default 30)
  LOG_LEVEL                     default INFO
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import sys
import types
import urllib.parse
import urllib.request

sys.path.insert(0, os.environ.get("MEARI_SRC", "/app/meari"))

# pylint: disable=wrong-import-position
from debug_tools.bootstrap import _bootstrap_integration_modules  # noqa: E402
from debug_tools.devices import _select_device  # noqa: E402

_LOG = logging.getLogger("meari-bridge")


def _env(name: str, default: str | None = None, *, required: bool = False) -> str:
    value = os.environ.get(name, default)
    if required and not value:
        raise SystemExit(f"{name} is required")
    return value or ""


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        writer.close()


async def _serve_fixed_port(coord, port: int) -> asyncio.Server:
    """Forward a fixed loopback port to the coordinator's current stream port."""

    async def handle(reader, writer):
        target = coord.stream_port
        if not target:
            writer.close()
            return
        try:
            up_reader, up_writer = await asyncio.open_connection("127.0.0.1", target)
        except OSError as exc:
            _LOG.warning("Stream server on port %s unreachable: %s", target, exc)
            writer.close()
            return
        await asyncio.gather(_pipe(reader, up_writer), _pipe(up_reader, writer))

    return await asyncio.start_server(handle, "127.0.0.1", port)


def _viewer_count(url: str) -> int:
    """Count go2rtc consumers of a stream that are not ffmpeg (Frigate's reader)."""
    with urllib.request.urlopen(url, timeout=5) as resp:
        stream = json.load(resp)
    consumers = stream.get("consumers") or []
    return sum(
        1
        for consumer in consumers
        if not str(consumer.get("user_agent", "")).startswith("FFmpeg")
    )


async def _wake_for_viewer(coord, hold: float) -> None:
    """Wake the camera only for the hold time.

    The public wake_camera() can't be used because it keeps the camera live for the
    whole MEARI_MOTION_TIMEOUT. A longer time set by a motion is kept.
    """
    # pylint: disable=protected-access
    coord._extend_live_deadline(hold)
    await asyncio.to_thread(coord._send_wake)


async def _wake_while_watched(coord, api: str, stream: str, hold: float) -> None:
    """Keep the camera live while somebody watches the stream in go2rtc."""
    url = f"{api.rstrip('/')}/api/streams?src={urllib.parse.quote(stream)}"
    watching = False
    while True:
        await asyncio.sleep(5)
        try:
            viewers = await asyncio.to_thread(_viewer_count, url)
        except (OSError, ValueError) as exc:
            _LOG.debug("go2rtc API unavailable: %s", exc)
            continue
        if viewers:
            if not watching:
                _LOG.info("%d viewer(s) on %s; waking the camera", viewers, stream)
                await _wake_for_viewer(coord, hold)
            else:
                # Local deadline only; no further cloud wake calls while watched.
                coord._extend_live_deadline(hold)  # pylint: disable=protected-access
            watching = True
        elif watching:
            _LOG.info("No viewers on %s; camera sleeps after %.0fs", stream, hold)
            watching = False


async def main() -> None:
    logging.basicConfig(
        level=_env("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    email = _env("MEARI_EMAIL", required=True)
    password = _env("MEARI_PASSWORD", required=True)
    country_code = _env("MEARI_COUNTRY_CODE", "FR")
    phone_code = _env("MEARI_PHONE_CODE", "33")
    profile = _env("MEARI_PROFILE", "iegeek")
    device_id = _env("MEARI_DEVICE_ID")
    sn = _env("MEARI_SN")
    if not device_id and not sn:
        raise SystemExit("MEARI_DEVICE_ID or MEARI_SN is required")
    port = int(_env("BRIDGE_PORT", "8099"))

    mods = _bootstrap_integration_modules()
    const = mods["const"]

    api = mods["api"].MeariApiClient(
        email=email,
        password=password,
        country_code=country_code,
        phone_code=phone_code,
        app_profile=profile,
    )
    await asyncio.to_thread(api.login)
    devices = await asyncio.to_thread(api.get_camera_devices)
    device = _select_device(devices, int(device_id) if device_id else None, sn or None)
    _LOG.info(
        "Selected %s (sn=%s, category=%s)",
        device.get("deviceName"),
        device.get("snNum"),
        device.get("_category"),
    )

    loop = asyncio.get_running_loop()
    coord = mods["coordinator"].CloudEdgeMeariCoordinator(
        hass=types.SimpleNamespace(loop=loop, data={}),
        email=email,
        password=password,
        device=device,
        country_code=country_code,
        phone_code=phone_code,
        app_profile=profile,
        settings={
            const.CONF_MOTION_WAKE: True,
            const.CONF_MOTION_TIMEOUT: int(_env("MEARI_MOTION_TIMEOUT", "120")),
            const.CONF_STREAM_QUALITY: _env("MEARI_QUALITY", "QHD"),
        },
    )

    state = {"awake": None, "motion": None}

    def on_change() -> None:
        awake, motion = coord.camera_awake, coord.motion_detected
        if (awake, motion) != (state["awake"], state["motion"]):
            state["awake"], state["motion"] = awake, motion
            _LOG.info("camera awake=%s motion=%s", awake, motion)

    coord.register_update_callback(lambda: loop.call_soon_threadsafe(on_change))
    coord.register_motion_callback(lambda: loop.call_soon_threadsafe(on_change))

    await coord.async_start()
    server = await _serve_fixed_port(coord, port)
    _LOG.info("Serving MPEG-TS on 127.0.0.1:%s", port)

    watcher = None
    if stream := _env("GO2RTC_STREAM"):
        watcher = asyncio.create_task(
            _wake_while_watched(
                coord,
                _env("GO2RTC_API", "http://127.0.0.1:1984"),
                stream,
                float(_env("WAKE_HOLD", "30")),
            )
        )
        _LOG.info("Waking the camera while go2rtc stream %s is watched", stream)

    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    await stop.wait()

    _LOG.info("Stopping")
    if watcher:
        watcher.cancel()
    server.close()
    await coord.async_stop()


if __name__ == "__main__":
    asyncio.run(main())
