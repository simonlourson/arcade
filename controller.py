"""Turns the arcade Mega's button messages into two virtual Xbox 360 gamepads.

    python controller.py           run the gamepads (needs the ViGEmBus driver)
    python controller.py --print   only show button presses (no driver needed)
"""
import argparse
import re
import sys
import time
import tomllib
from pathlib import Path

import serial
from serial.tools import list_ports

BAUD = 115200
MEGA_USB_ID = (0x2341, 0x0042)
FIRST_PIN, LAST_PIN = 22, 45
SILENCE_S = 0.5  # the Mega sends every 0.1 s; after this, release everything
RETRY_S = 1.0

XUSB_NAMES = {
    "UP": "DPAD_UP", "DOWN": "DPAD_DOWN", "LEFT": "DPAD_LEFT", "RIGHT": "DPAD_RIGHT",
    "A": "A", "B": "B", "X": "X", "Y": "Y",
    "LB": "LEFT_SHOULDER", "RB": "RIGHT_SHOULDER",
    "LS": "LEFT_THUMB", "RS": "RIGHT_THUMB",
    "START": "START", "BACK": "BACK", "GUIDE": "GUIDE",
}
TRIGGERS = ("LT", "RT")
MESSAGE = re.compile(rb"S([0-9A-F]{6})\r?\n")


def decode(line):
    """Return the 24-bit button state, or None if the line is incomplete."""
    match = MESSAGE.fullmatch(line)
    return int(match[1], 16) if match else None


def load_config(path):
    """Return (port or None, [{button: bit mask} for each player])."""
    with open(path, "rb") as file:
        config = tomllib.load(file)
    players, used = [], {}
    for player in ("player1", "player2"):
        masks = {}
        for button, pin in config.get(player, {}).items():
            where = f"{player}.{button}"
            if button not in XUSB_NAMES and button not in TRIGGERS:
                raise ValueError(f"{where}: unknown button")
            if type(pin) is not int or not FIRST_PIN <= pin <= LAST_PIN:
                raise ValueError(f"{where}: pin must be {FIRST_PIN} to {LAST_PIN}")
            if pin in used:
                raise ValueError(f"{where}: pin {pin} is already used by {used[pin]}")
            used[pin] = where
            masks[button] = 1 << (pin - FIRST_PIN)
        players.append(masks)
    return config.get("port"), players


def pressed_buttons(state, masks):
    return {button for button, mask in masks.items() if state & mask}


class PrintOutput:
    def __init__(self, number):
        self.number = number

    def send(self, buttons):
        print(f"Player {self.number}: {' '.join(sorted(buttons)) or '-'}", flush=True)


class GamepadOutput:
    def __init__(self, vgamepad):
        self.pad = vgamepad.VX360Gamepad()
        self.codes = {
            name: getattr(vgamepad.XUSB_BUTTON, f"XUSB_GAMEPAD_{code}")
            for name, code in XUSB_NAMES.items()
        }

    def send(self, buttons):
        self.pad.reset()
        for button in buttons:
            if button not in TRIGGERS:
                self.pad.press_button(self.codes[button])
        self.pad.left_trigger(255 if "LT" in buttons else 0)
        self.pad.right_trigger(255 if "RT" in buttons else 0)
        self.pad.update()


class Players:
    """Sends each player's buttons to their output, only when they change."""

    def __init__(self, masks, outputs):
        self.players = list(zip(masks, outputs))
        self.last = [set() for _ in self.players]

    def apply(self, state):
        for i, (masks, output) in enumerate(self.players):
            buttons = pressed_buttons(state, masks)
            if buttons != self.last[i]:
                output.send(buttons)
                self.last[i] = buttons


def find_port():
    for port in list_ports.comports():
        if (port.vid, port.pid) == MEGA_USB_ID:
            return port.device
    return None


def read_board(port, players):
    """Forward messages until the board is unplugged (SerialException)."""
    with serial.Serial(port, BAUD, timeout=0.1) as board:
        print(f"Connected to {port}", flush=True)
        heard_at = time.monotonic()
        pending = b""
        while True:
            pending += board.readline()
            if pending.endswith(b"\n"):
                state = decode(pending)
                pending = b""
                if state is not None:
                    heard_at = time.monotonic()
                    players.apply(state)
            if time.monotonic() - heard_at > SILENCE_S:
                players.apply(0)


def make_outputs(print_only):
    if print_only:
        return [PrintOutput(1), PrintOutput(2)]
    try:
        import vgamepad  # connects to the driver on import
    except Exception as error:
        sys.exit(f"Cannot use the virtual gamepads ({error}).\n"
                 "Is the ViGEmBus driver installed? --print works without it.")
    return [GamepadOutput(vgamepad), GamepadOutput(vgamepad)]


def main():
    parser = argparse.ArgumentParser(description="Arcade controller")
    parser.add_argument("--print", action="store_true", dest="print_only",
                        help="show button presses instead of creating gamepads")
    parser.add_argument("--config", default=Path(__file__).with_name("arcade.toml"))
    args = parser.parse_args()

    try:
        fixed_port, masks = load_config(args.config)
    except (OSError, ValueError) as error:
        sys.exit(f"Problem in {args.config}: {error}")
    players = Players(masks, make_outputs(args.print_only))

    last_problem = None
    while True:
        port = fixed_port or find_port()
        try:
            if port is None:
                raise serial.SerialException("Mega not found, waiting for it")
            last_problem = None
            read_board(port, players)
        except serial.SerialException as error:
            players.apply(0)
            if str(error) != last_problem:
                last_problem = str(error)
                print(last_problem, flush=True)
            time.sleep(RETRY_S)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
