#!/usr/bin/env python3

import os
import signal
import sys
import time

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


def port_count():
    return int(os.getenv("TOTAL_PORTS", "8"))


def get_current_port():
    config = credentials()
    if config is None:
        print("ERROR: Missing required environment variables!")
        print("Set PIKVM_HOST, PIKVM_USER, and PIKVM_PASS")
        return None
    host, user, password = config
    try:
        resp = requests.get(
            f"{host}/api/switch",
            auth=HTTPBasicAuth(user, password),
            verify=True,
            timeout=5,
        )
        data = resp.json()
        return data["result"]["summary"]["active_port"]
    except Exception as e:
        print(f"Error getting port: {e}")
        return None


def set_port(port):
    config = credentials()
    if config is None:
        print("ERROR: Missing required environment variables!")
        print("Set PIKVM_HOST, PIKVM_USER, and PIKVM_PASS")
        return False
    host, user, password = config
    try:
        resp = requests.post(
            f"{host}/api/switch/set_active?port={port}",
            auth=HTTPBasicAuth(user, password),
            verify=True,
            timeout=5,
        )
        return resp.status_code == 200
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
    new_port = (current - 1) % total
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
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    if credentials() is None:
        print("ERROR: Missing required environment variables!")
        print("Set PIKVM_HOST, PIKVM_USER, and PIKVM_PASS")
        print("Either export them or create a .env file")
        sys.exit(1)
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

    keybow.setup()
    set_all_leds(*COLOR_IDLE)
    print("Ready. Waiting for button presses...")
    signal.pause()


if __name__ == "__main__":
    main()
