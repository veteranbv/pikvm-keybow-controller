"""Run the whole controller with a stand-in for Keybow and a local fake PiKVM."""

import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

CONTROLLER = Path(__file__).resolve().parents[1] / "src" / "pikvm_keybow.py"
PREV, HOME, NEXT = 6, 3, 0

# Takes key indices from stdin and writes each LED frame as left, center, right.
STAND_IN = """
import atexit, json, os, sys, threading

frames = open(os.environ["FRAMES"], "a", buffering=1)
leds = {}
handlers = []


def on():
    return handlers.append


def set_led(index, r, g, b):
    leds[index] = (r, g, b)


def show():
    frames.write(json.dumps([leds[index] for index in (9, 6, 3)]) + "\\n")


def lights_off():
    leds.update({index: (0, 0, 0) for index in leds})
    show()


def press_keys():
    for line in sys.stdin:
        for pressed in (True, False):
            handlers[0](int(line), pressed)


def setup():
    atexit.register(lights_off)
    threading.Thread(target=press_keys, daemon=True).start()
"""

IDLE = [[20, 20, 20]] * 3
RED = [[255, 0, 0]] * 3
OFF = [[0, 0, 0]] * 3


class FakePiKVM(http.server.BaseHTTPRequestHandler):
    active_port = 0
    status = 200
    requests = []

    def respond(self):
        self.requests.append(f"{self.command} {self.path}")
        status = 200 if self.path == "/login" else self.status
        body = json.dumps({"result": {"summary": {"active_port": self.active_port}}})
        self.send_response(status)
        if status == 302:
            self.send_header("Location", "/login")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body.encode())

    do_GET = do_POST = respond

    def log_message(self, *args):
        pass


class Buttons(unittest.TestCase):
    def setUp(self):
        FakePiKVM.status = 200
        FakePiKVM.requests.clear()
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakePiKVM)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.host = f"http://127.0.0.1:{server.server_port}"
        folder = tempfile.TemporaryDirectory(prefix="keybow-buttons-")
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "keybow.py").write_text(STAND_IN, encoding="utf-8")

    def start(self, ports="8", host=None):
        self.process = subprocess.Popen(
            [sys.executable, str(CONTROLLER)],
            cwd=self.folder,
            env={
                "PATH": os.defpath,
                "PYTHONPATH": str(self.folder),
                "FRAMES": str(self.folder / "frames"),
                "NO_PROXY": "127.0.0.1",
                "PIKVM_HOST": host or self.host,
                "PIKVM_USER": "synthetic-user",
                "PIKVM_PASS": "synthetic-password",
                "TOTAL_PORTS": ports,
            },
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        # Output that never arrives ends the test instead of blocking it.
        watchdog = threading.Timer(20, self.process.kill)
        watchdog.start()
        self.addCleanup(self.process.communicate)
        self.addCleanup(self.process.kill)
        self.addCleanup(watchdog.cancel)

    def read_until(self, text):
        for line in self.process.stdout:
            if text in line:
                return line.strip()
        self.fail(f"the log never said {text!r}")

    def press(self, key):
        self.process.stdin.write(f"{key}\n")
        self.process.stdin.flush()

    def stop(self):
        self.process.terminate()
        self.process.wait(timeout=20)
        frames = (self.folder / "frames").read_text(encoding="utf-8")
        return [json.loads(line) for line in frames.splitlines()]

    def test_each_button_switches_to_the_right_port(self):
        self.start()
        self.read_until("Ready")
        # PiKVM reports -1 while no port is active.
        for active, key, port in (
            (3, PREV, 2),
            (0, PREV, 7),
            (-1, PREV, 7),
            (3, NEXT, 4),
            (7, NEXT, 0),
            (-1, NEXT, 0),
            (5, HOME, 0),
        ):
            with self.subTest(active=active, key=key):
                FakePiKVM.active_port = active
                FakePiKVM.requests.clear()
                self.press(key)
                self.read_until(f"Switched to port {port}")
                asked = [] if key == HOME else ["GET /api/switch"]
                switched = [f"POST /api/switch/set_active?port={port}"]
                self.assertEqual(FakePiKVM.requests, asked + switched)

    def test_lights_show_the_button_and_go_out_on_stop(self):
        self.start()
        for key in (PREV, HOME, NEXT):
            self.press(key)
            self.read_until("Switched to port")
        idle = IDLE[0]
        orange, green, cyan = [255, 100, 0], [0, 255, 0], [0, 255, 100]
        self.assertEqual(
            self.stop(),
            [
                IDLE,
                [orange, idle, idle],
                IDLE,
                [idle, green, idle],
                IDLE,
                [idle, idle, cyan],
                IDLE,
                OFF,
            ],
        )

    def test_refused_and_redirected_requests_are_errors(self):
        self.start()
        self.read_until("Ready")
        for status in (302, 403, 500):
            FakePiKVM.status = status
            for key in (PREV, HOME, NEXT):
                with self.subTest(status=status, key=key):
                    FakePiKVM.requests.clear()
                    self.press(key)
                    self.assertIn(str(status), self.read_until("Error"))
                    self.assertEqual(len(FakePiKVM.requests), 1)
        FakePiKVM.status = 200
        self.press(HOME)
        self.read_until("Switched to port 0")
        self.assertEqual(self.stop()[:19], [IDLE] + [RED, IDLE] * 9)

    def test_an_address_without_tls_stops_the_start(self):
        for host in (
            "http://pikvm.invalid",
            "HTTP://pikvm.invalid",
            "http://localhost@pikvm.invalid",
            "http://127.0.0.1.pikvm.invalid",
            "pikvm.invalid",
            "https://",
            "https://[pikvm.invalid",
        ):
            with self.subTest(host=host):
                self.start(host=host)
                self.read_until("PIKVM_HOST must start with https://")
                self.assertEqual(self.process.wait(timeout=20), 1)
        self.assertFalse((self.folder / "frames").exists())
        self.start(host="HTTPS://pikvm.invalid")
        self.read_until("Ready")

    def test_impossible_port_counts_stop_the_start(self):
        for ports in ("0", "-8", "", "eight"):
            with self.subTest(ports=ports):
                self.start(ports)
                self.read_until("TOTAL_PORTS must be a whole number")
                self.assertEqual(self.process.wait(timeout=20), 1)
        self.assertFalse((self.folder / "frames").exists())


if __name__ == "__main__":
    unittest.main()
