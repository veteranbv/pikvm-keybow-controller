#!/usr/bin/env python3

import os
import signal
import sys
import time
from urllib.parse import urlsplit

import requests
from requests.auth import HTTPBasicAuth

# Keybow Mini indices are not positional. Left, center, and right keys are 6, 3, and 0.
# LEDs are 9, 6, and 3. keybow.setup() uses the 12-key map, and these three buttons sit on it.
KEY_LEFT = 6
KEY_CENTER = 3
KEY_RIGHT = 0

LED_LEFT = 9
LED_CENTER = 6
LED_RIGHT = 3

COLOR_IDLE = (20, 20, 20)
COLOR_PREV = (255, 100, 0)
COLOR_NEXT = (0, 255, 100)
COLOR_HOME = (0, 255, 0)
COLOR_ERROR = (255, 0, 0)

keybow = None


def credentials():
    host = os.getenv("PIKVM_HOST")
    user = os.getenv("PIKVM_USER")
    password = os.getenv("PIKVM_PASS")
    if not host or not user or not password:
        return None
    return host, user, password


def require_https(host):
    """Every request carries the password. Only this device itself may be asked without TLS."""
    try:
        url = urlsplit(host)
        name = url.hostname
    except ValueError:
        name = None
    if not name or url.scheme != "https" and (
        url.scheme != "http" or name not in ("127.0.0.1", "localhost")
    ):
        sys.exit(
            "ERROR: PIKVM_HOST must start with https://, "
            "or the PiKVM password would cross the network unencrypted"
        )


def port_count():
    value = os.getenv("TOTAL_PORTS", "8")
    try:
        ports = int(value)
    except ValueError:
        ports = 0
    if ports < 1:
        sys.exit(f"ERROR: TOTAL_PORTS must be a whole number from 1 up, not {value!r}")
    return ports


def pikvm_request(method, path):
    config = credentials()
    if config is None:
        return None
    host, user, password = config
    # A redirect would turn the POST into a GET, and a login page answers that with 200.
    resp = requests.request(
        method,
        f"{host}{path}",
        auth=HTTPBasicAuth(user, password),
        timeout=5,
        allow_redirects=False,
    )
    if resp.status_code != 200:
        raise requests.HTTPError(f"PiKVM answered with status {resp.status_code}")
    return resp


def missing_credentials():
    print("ERROR: Missing required environment variables!")
    print("Set PIKVM_HOST, PIKVM_USER, and PIKVM_PASS")


def get_current_port():
    try:
        resp = pikvm_request("GET", "/api/switch")
        if resp is None:
            missing_credentials()
            return None
        data = resp.json()
        return data["result"]["summary"]["active_port"]
    except Exception as e:
        print(f"Error getting port: {e}")
        return None


def set_port(port):
    try:
        resp = pikvm_request("POST", f"/api/switch/set_active?port={port}")
        if resp is None:
            missing_credentials()
            return False
        return True
    except Exception as e:
        print(f"Error setting port: {e}")
        return False


def set_all_leds(r, g, b):
    keybow.set_led(LED_LEFT, r, g, b)
    keybow.set_led(LED_CENTER, r, g, b)
    keybow.set_led(LED_RIGHT, r, g, b)
    keybow.show()


def flash_led(led_index, color, duration=0.2):
    keybow.set_led(led_index, *color)
    keybow.show()
    time.sleep(duration)
    set_all_leds(*COLOR_IDLE)


def flash_error():
    set_all_leds(*COLOR_ERROR)
    time.sleep(0.3)
    set_all_leds(*COLOR_IDLE)


def go_prev(total):
    current = get_current_port()
    if current is None:
        flash_error()
        return
    # PiKVM reports -1 while no port is active. PREV then goes to the last port.
    new_port = (max(current, 0) - 1) % total
    if set_port(new_port):
        flash_led(LED_LEFT, COLOR_PREV)
        print(f"Switched to port {new_port}")
    else:
        flash_error()


def go_next(total):
    current = get_current_port()
    if current is None:
        flash_error()
        return
    new_port = (current + 1) % total
    if set_port(new_port):
        flash_led(LED_RIGHT, COLOR_NEXT)
        print(f"Switched to port {new_port}")
    else:
        flash_error()


def go_home():
    if set_port(0):
        flash_led(LED_CENTER, COLOR_HOME)
        print("Switched to port 0 (home)")
    else:
        flash_error()


def main():
    global keybow
    # Under systemd, Python would hold log lines back until its buffer is full.
    sys.stdout.reconfigure(line_buffering=True)
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    if credentials() is None:
        missing_credentials()
        print("Either export them or create a .env file")
        sys.exit(1)
    require_https(os.environ["PIKVM_HOST"])
    ports = port_count()

    import keybow as keybow_module

    keybow = keybow_module
    print("PiKVM Keybow Controller starting...")
    print(f"Target: {os.environ['PIKVM_HOST']}")
    print(f"Ports: {ports}")
    print("Button mapping: [PREV] [HOME] [NEXT]")

    @keybow.on()
    def handle_key(index, state):
        if not state:
            return
        if index == KEY_LEFT:
            go_prev(ports)
        elif index == KEY_CENTER:
            go_home()
        elif index == KEY_RIGHT:
            go_next(ports)

    # A normal exit lets the Keybow library turn the lights off.
    signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(0))
    keybow.setup()
    set_all_leds(*COLOR_IDLE)
    print("Ready. Waiting for button presses...")
    signal.pause()


if __name__ == "__main__":
    main()
