#!/usr/bin/env python3
"""POST a JSON body -> displays it in the json-deeplink-viewer app on a
local (headless) Android emulator -> responds with a PNG screenshot of
the rendered result.

Zero dependencies (stdlib only). Run: python3 json_screenshot_api.py
"""
import json
import os
import subprocess
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ANDROID_HOME = os.environ.get("ANDROID_HOME", "/opt/homebrew/share/android-commandlinetools")
ADB = os.environ.get("ADB", os.path.join(ANDROID_HOME, "platform-tools", "adb"))
DEVICE = os.environ.get("ADB_DEVICE", "emulator-5554")
COMPONENT = os.environ.get("JSON_VIEWER_COMPONENT", "com.cuttlefish.jsonviewer/.MainActivity")
DEEPLINK = os.environ.get("JSON_VIEWER_DEEPLINK", "jsonviewer://open")
PORT = int(os.environ.get("PORT", "8500"))
MAX_JSON_BYTES = int(os.environ.get("MAX_JSON_BYTES", str(8 * 1024 * 1024)))
RENDER_WAIT_SEC = float(os.environ.get("RENDER_WAIT_SEC", "0.9"))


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
        if self.path != "/api/json":
            return self._json(404, {"error": "not found"})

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

        png = screenshot_png()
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
