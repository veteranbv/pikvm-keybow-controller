#!/usr/bin/env python3

import keybow
import signal

keybow.setup()

@keybow.on()
def handle_key(index, state):
    action = "pressed" if state else "released"
    print(f"Key {index} {action}")

print("Press any key to see its index. Ctrl+C to exit.\n")
print("Expected mapping for Keybow Mini:")
print("  Physical LEFT   = Key 6")
print("  Physical CENTER = Key 3")
print("  Physical RIGHT  = Key 0")
print()

signal.pause()
