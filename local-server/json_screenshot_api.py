#!/usr/bin/env python3
"""POST a JSON body -> displays it in the json-deeplink-viewer app on a
local (headless) Android emulator -> responds with a PNG screenshot of
the rendered result.

Zero dependencies (stdlib only). Run: python3 json_screenshot_api.py
"""
import io
import json
import os
import re
import subprocess
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

try:
    from PIL import Image, ImageChops, ImageStat
    HAVE_PIL = True
except ImportError:
    HAVE_PIL = False

ANDROID_HOME = os.environ.get("ANDROID_HOME", "/opt/homebrew/share/android-commandlinetools")
ADB = os.environ.get("ADB", os.path.join(ANDROID_HOME, "platform-tools", "adb"))
DEVICE = os.environ.get("ADB_DEVICE", "emulator-5554")
COMPONENT = os.environ.get("JSON_VIEWER_COMPONENT", "com.cuttlefish.jsonviewer/.MainActivity")
DEEPLINK = os.environ.get("JSON_VIEWER_DEEPLINK", "jsonviewer://open")
PORT = int(os.environ.get("PORT", "8500"))
MAX_JSON_BYTES = int(os.environ.get("MAX_JSON_BYTES", str(8 * 1024 * 1024)))
RENDER_WAIT_SEC = float(os.environ.get("RENDER_WAIT_SEC", "0.9"))
SCROLL_SETTLE_SEC = float(os.environ.get("SCROLL_SETTLE_SEC", "0.35"))
MAX_SCROLLS = int(os.environ.get("MAX_SCROLLS", "25"))
STRIP_H = 24           # px band used to compare alignment between two shots
MIN_SHIFT = 40         # ignore shifts smaller than this (noise / no real scroll)
MATCH_THRESHOLD = 8.0  # max avg per-channel-byte diff to accept an alignment
# Fraction of the screen height reserved for fixed, non-scrolling chrome:
# status bar + our app's toolbar at top, the system gesture-nav pill at the
# bottom. Both are pixel-identical across every screenshot, so if the
# alignment search is allowed to match against them it "wins" with a
# near-zero diff score against the wrong offset. Comparisons and stitched
# bands are confined to the window between these margins.
TOP_MARGIN_FRAC = 0.12
BOTTOM_MARGIN_FRAC = 0.06


def adb(*args, timeout=30):
    return subprocess.run([ADB, "-s", DEVICE, *args], capture_output=True, timeout=timeout)


def show_json_on_device(json_text):
    # `adb shell` joins its args into one string and re-parses it through a
    # shell *on the device*, so a JSON payload full of double quotes gets
    # torn apart on that second pass unless wrapped in POSIX single quotes
    # here (embedded ' escaped as '\'').
    escaped = "'" + json_text.replace("'", "'\\''") + "'"
    remote_cmd = "am start -W -a android.intent.action.VIEW -d '%s' --es json %s %s" % (
        DEEPLINK, escaped, COMPONENT
    )
    return adb("shell", remote_cmd, timeout=30)


def screenshot_png():
    r = subprocess.run([ADB, "-s", DEVICE, "exec-out", "screencap", "-p"],
                       capture_output=True, timeout=30)
    return r.stdout if r.returncode == 0 else None


def screen_size():
    r = adb("shell", "wm size", timeout=10)
    m = re.search(r"(\d+)x(\d+)", r.stdout.decode())
    if not m:
        raise RuntimeError("could not parse `wm size` output: %r" % r.stdout)
    return int(m.group(1)), int(m.group(2))


def swipe_scroll(width, height, reverse=False):
    x = width // 2
    y_start, y_end = int(height * 0.85), int(height * 0.20)
    if reverse:
        y_start, y_end = y_end, y_start
    adb("shell", "input swipe %d %d %d %d 400" % (x, y_start, x, y_end), timeout=10)
    time.sleep(SCROLL_SETTLE_SEC)


def scroll_to_top(width, height):
    # The app resets scroll on every fresh payload, but this is a cheap
    # defensive measure against any other stale scroll state.
    for _ in range(4):
        swipe_scroll(width, height, reverse=True)


def _strip_diff_score(a, b):
    d = ImageChops.difference(a, b)
    return sum(ImageStat.Stat(d).sum)


def find_shift(prev, cur, top, bottom):
    """How many rows of new content `cur` reveals vs. `prev` within the
    [top, bottom) scrollable window, i.e. the scroll distance in screenshot
    pixels. Returns None if no confident alignment is found (treated by the
    caller as "stop, nothing new")."""
    w, _ = prev.size
    cur_top_strip = cur.crop((0, top, w, top + STRIP_H))

    if ImageChops.difference(prev, cur).getbbox() is None:
        return 0  # frames identical -> the swipe had no effect (at the bottom)

    def score_at(d):
        prev_strip = prev.crop((0, top + d, w, top + d + STRIP_H))
        return _strip_diff_score(prev_strip, cur_top_strip)

    max_d = bottom - top - STRIP_H
    coarse_range = range(MIN_SHIFT, max_d, 4)
    best_d, best_score = None, None
    for d in coarse_range:
        s = score_at(d)
        if best_score is None or s < best_score:
            best_d, best_score = d, s

    if best_d is None:
        return None
    for d in range(max(MIN_SHIFT, best_d - 4), min(max_d, best_d + 5)):
        s = score_at(d)
        if s < best_score:
            best_d, best_score = d, s

    avg = best_score / (w * STRIP_H * 3)
    if avg > MATCH_THRESHOLD:
        return None
    return best_d


def capture_fullpage_png():
    width, height = screen_size()
    top = int(height * TOP_MARGIN_FRAC)
    bottom = height - int(height * BOTTOM_MARGIN_FRAC)

    scroll_to_top(width, height)
    shots = [Image.open(io.BytesIO(screenshot_png())).convert("RGB")]
    shifts = []  # shifts[i] = new rows shot[i+1] contributes vs shot[i]

    for _ in range(MAX_SCROLLS):
        swipe_scroll(width, height)
        cur = Image.open(io.BytesIO(screenshot_png())).convert("RGB")
        shift = find_shift(shots[-1], cur, top, bottom)
        if not shift or shift < MIN_SHIFT:
            break
        shots.append(cur)
        shifts.append(shift)

    # First band: everything above the bottom margin of the first shot
    # (keeps the status bar + toolbar once, drops the nav-bar sliver).
    bands = [shots[0].crop((0, 0, width, bottom))]
    total_h = bands[0].height
    for shift in shifts:
        total_h += shift

    stitched = Image.new("RGB", (width, total_h))
    y = 0
    stitched.paste(bands[0], (0, 0))
    y = bands[0].height
    for i, shift in enumerate(shifts):
        band = shots[i + 1].crop((0, bottom - shift, width, bottom))
        stitched.paste(band, (0, y))
        y += shift

    buf = io.BytesIO()
    stitched.save(buf, format="PNG")
    return buf.getvalue()


class Handler(BaseHTTPRequestHandler):
    server_version = "json-screenshot-api/1.0"

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/health":
            st = adb("get-state", timeout=10)
            self._json(200, {"ok": st.returncode == 0 and st.stdout.decode().strip() == "device",
                             "device": DEVICE})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/api/json":
            return self._json(404, {"error": "not found"})
        full_page = parse_qs(parsed.query).get("full", ["0"])[0] not in ("0", "", "false")
        if full_page and not HAVE_PIL:
            return self._json(501, {
                "error": "full-page stitching needs Pillow; run this server with "
                         "local-server/.venv/bin/python3 (see README)"
            })

        length = int(self.headers.get("Content-Length", 0))
        if length <= 0:
            return self._json(400, {"error": "empty body"})
        if length > MAX_JSON_BYTES:
            return self._json(413, {"error": "payload too large (max %d bytes)" % MAX_JSON_BYTES})

        raw = self.rfile.read(length)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            return self._json(400, {"error": "body is not valid UTF-8"})
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as e:
            return self._json(400, {"error": "invalid JSON: %s" % str(e)})

        normalized = json.dumps(parsed)  # ensure_ascii=True -> safe for shell transport
        try:
            r = show_json_on_device(normalized)
        except subprocess.TimeoutExpired:
            return self._json(500, {"error": "adb am start timed out"})
        output = (r.stdout.decode(errors="replace") + r.stderr.decode(errors="replace")).strip()
        if r.returncode != 0 or "Error:" in output:
            return self._json(500, {"error": output or "am start failed"})

        time.sleep(RENDER_WAIT_SEC)  # let the WebView finish rendering the tree

        try:
            png = capture_fullpage_png() if full_page else screenshot_png()
        except Exception as e:
            return self._json(500, {"error": "screenshot failed: %s" % e})
        if not png:
            return self._json(500, {"error": "screenshot failed"})

        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(png)))
        self.send_header("X-Json-Bytes", str(len(normalized)))
        self.end_headers()
        self.wfile.write(png)

    def log_message(self, fmt, *args):
        print("[json-screenshot-api] " + fmt % args, flush=True)


if __name__ == "__main__":
    print("[json-screenshot-api] listening on :%d, device %s" % (PORT, DEVICE), flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
