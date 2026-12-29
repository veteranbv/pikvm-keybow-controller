#!/usr/bin/env python3

import os
import signal
import stat
import sys
import time
from pathlib import Path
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

# EX_CONFIG (sysexits.h): tells systemd not to restart-loop on invalid config.
CONFIG_EXIT_CODE = 78
DEFAULT_PORTS = 8
# PiKVM Switch supports up to 5 daisy-chained 4-port units (ports 0 to 19).
MAX_PORTS = 20

HTTPS_ERROR = (
    "ERROR: PIKVM_HOST must start with https://, "
    "or the PiKVM password would cross the network unencrypted"
)

keybow = None


def config_error(message):
    print(message, file=sys.stderr)
    sys.exit(CONFIG_EXIT_CODE)


def find_env_file():
    for candidate in (Path(".env"), Path(__file__).resolve().parent / ".env"):
        if candidate.exists() or candidate.is_symlink():
            return candidate
    return None


def validate_env_permissions(path):
    """Refuse a .env file that group or other users can read or write."""
    try:
        st = os.stat(path)
    except OSError as err:
        raise ValueError(f"ERROR: cannot inspect {path}: {err}") from err
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"ERROR: {path} must be a regular file")
    mode = stat.S_IMODE(st.st_mode)
    if mode & 0o077:
        raise ValueError(
            f"ERROR: {path} has permissions {mode:04o}; "
            f"run 'chmod 600 {path}' so other users cannot read the PiKVM password"
        )


def load_env_file():
    env_path = find_env_file()
    if env_path is None:
        return
    try:
        validate_env_permissions(env_path)
    except ValueError as err:
        config_error(str(err))
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(dotenv_path=env_path)


def credentials():
    host = os.getenv("PIKVM_HOST")
    user = os.getenv("PIKVM_USER")
    password = os.getenv("PIKVM_PASS")
    if not host or not user or not password:
        return None
    if not host.strip() or not user.strip() or not password.strip():
        return None
    return host, user, password


def validate_host(host):
    """Validate PIKVM_HOST before sending Basic Auth credentials.

    Every request carries the password. Only local loopback (localhost,
    127.0.0.1) may be asked without TLS.
    """
    if (
        not isinstance(host, str)
        or not host
        or "\\" in host
        or any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in host)
    ):
        raise ValueError(HTTPS_ERROR)
    try:
        url = urlsplit(host)
        name = url.hostname
        port = url.port
    except ValueError as err:
        raise ValueError(HTTPS_ERROR) from err
    if (
        not name
        or (port is not None and port < 1)
        or url.username is not None
        or url.password is not None
        or url.query
        or url.fragment
    ):
        raise ValueError(HTTPS_ERROR)
    if url.scheme != "https" and (
        url.scheme != "http" or name not in ("127.0.0.1", "localhost")
    ):
        raise ValueError(HTTPS_ERROR)
    return host.rstrip("/")


def require_https(host):
    """Every request carries the password. Only this device itself may be asked without TLS."""
    try:
        return validate_host(host)
    except ValueError as err:
        config_error(str(err))


def validate_port_count(value):
    if isinstance(value, bool):
        raise ValueError(
            f"TOTAL_PORTS must be a whole number from 1 to {MAX_PORTS}, not {value!r}"
        )
    if isinstance(value, int):
        ports = value
    elif isinstance(value, str) and value.isascii() and value.isdigit():
        ports = int(value)
    else:
        raise ValueError(
            f"TOTAL_PORTS must be a whole number from 1 to {MAX_PORTS}, not {value!r}"
        )
    if not 1 <= ports <= MAX_PORTS:
        raise ValueError(
            f"TOTAL_PORTS must be a whole number from 1 to {MAX_PORTS}, not {value!r}"
        )
    return ports


def port_count():
    value = os.getenv("TOTAL_PORTS")
    if value is None:
        return DEFAULT_PORTS
    try:
        return validate_port_count(value)
    except ValueError as err:
        config_error(f"ERROR: {err}")


def pikvm_request(method, path):
    config = credentials()
    if config is None:
        return None
    host, user, password = config
    base_url = validate_host(host)
    # A redirect would turn the POST into a GET, and a login page answers that with 200.
    resp = requests.request(
        method,
        f"{base_url}{path}",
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
        active_port = data["result"]["summary"]["active_port"]
        if (
            not isinstance(active_port, int)
            or isinstance(active_port, bool)
            or active_port < -1
        ):
            raise ValueError(f"Invalid active_port from PiKVM: {active_port!r}")
        return active_port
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
    total = validate_port_count(total)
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
    total = validate_port_count(total)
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
    sys.stderr.reconfigure(line_buffering=True)
    load_env_file()
    config = credentials()
    if config is None:
        missing_credentials()
        config_error("Either export them or create a .env file")
    host = require_https(config[0])
    ports = port_count()

    import keybow as keybow_module

    keybow = keybow_module
    print("PiKVM Keybow Controller starting...")
    print(f"Target: {host}")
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
