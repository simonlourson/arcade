"""Turns the arcade Mega's button messages into two virtual Xbox 360 gamepads.

    python controller.py           run the gamepads (needs the ViGEmBus driver)
    python controller.py --print   only show button presses (no driver needed)
"""
import argparse
import re
import sys
import threading
import time
import tomllib
from collections import deque
from pathlib import Path

import psutil
import serial
from serial.tools import list_ports

BAUD = 115200
MEGA_USB_ID = (0x2341, 0x0042)
FIRST_PIN, LAST_PIN = 22, 45
SILENCE_S = 0.5  # the Mega sends every 0.1 s; after this, release everything
RETRY_S = 1.0
TAP_S = 0.1      # how long a shift key is held when sent on its own
GAME_CHECK_S = 2.0  # how often the running programs are checked

XUSB_NAMES = {
    "UP": "DPAD_UP", "DOWN": "DPAD_DOWN", "LEFT": "DPAD_LEFT", "RIGHT": "DPAD_RIGHT",
    "A": "A", "B": "B", "X": "X", "Y": "Y",
    "LB": "LEFT_SHOULDER", "RB": "RIGHT_SHOULDER",
    "LS": "LEFT_THUMB", "RS": "RIGHT_THUMB",
    "START": "START", "BACK": "BACK", "GUIDE": "GUIDE",
}
TRIGGERS = ("LT", "RT")
# Push the left stick fully in one direction. Opposite directions cancel out.
STICK = {"LS_UP": (0, 1), "LS_DOWN": (0, -1), "LS_LEFT": (-1, 0), "LS_RIGHT": (1, 0)}
STICK_MAX = 32767
MESSAGE = re.compile(rb"S([0-9A-F]{6})\r?\n")


def decode(line):
    """Return the 24-bit button state, or None if the line is incomplete."""
    match = MESSAGE.fullmatch(line)
    return int(match[1], 16) if match else None


def is_button(name):
    return name in XUSB_NAMES or name in TRIGGERS or name in STICK


class PlayerConfig:
    def __init__(self, masks, shift_key=None, shifted=None):
        self.masks = masks          # {button: bit mask in the Mega's state}
        self.shift_key = shift_key  # button that changes the others, or None
        self.shifted = shifted or {}  # {button: button sent while shifted}


def load_shift(player, table, masks):
    shift_key = table.get("key")
    if shift_key not in masks:
        raise ValueError(f"{player}.shift.key: must be one of {player}'s buttons")
    shifted = {}
    for button, value in table.items():
        if button == "key":
            continue
        where = f"{player}.shift.{button}"
        if button not in masks:
            raise ValueError(f"{where}: not one of {player}'s buttons")
        if button == shift_key:
            raise ValueError(f"{where}: the shift key cannot shift itself")
        if not isinstance(value, str) or not is_button(value):
            raise ValueError(f"{where}: unknown button {value!r}")
        shifted[button] = value
    return shift_key, shifted


class HoldRule:
    """Pressing button `taps` times within `seconds` keeps it held."""

    def __init__(self, button, taps, seconds, players):
        self.button, self.taps, self.seconds, self.players = button, taps, seconds, players


class Game:
    def __init__(self, name, processes, holds):
        self.name = name
        self.processes = processes  # lower-case program names, e.g. "cuphead.exe"
        self.holds = holds


def check_keys(where, table, allowed):
    unknown = set(table) - set(allowed)
    if unknown:
        raise ValueError(f"{where}: unknown setting {', '.join(sorted(unknown))}")


def load_hold(where, table):
    check_keys(where, table, ("button", "taps", "seconds", "players"))
    button = table.get("button")
    if not isinstance(button, str) or not is_button(button):
        raise ValueError(f"{where}.button: unknown button {button!r}")
    taps = table.get("taps")
    if type(taps) is not int or taps < 2:
        raise ValueError(f"{where}.taps: must be a whole number, at least 2")
    seconds = table.get("seconds")
    if type(seconds) not in (int, float) or seconds <= 0:
        raise ValueError(f"{where}.seconds: must be a number above 0")
    players = table.get("players", [1, 2])
    if not isinstance(players, list) or not players or not set(players) <= {1, 2}:
        raise ValueError(f"{where}.players: must be [1], [2] or [1, 2]")
    return HoldRule(button, taps, seconds, set(players))


def load_games(tables):
    if not isinstance(tables, list):
        raise ValueError("games must be written [[game]], with two brackets")
    games = []
    for number, table in enumerate(tables, 1):
        name = table.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError(f"game {number}: needs a name")
        check_keys(name, table, ("name", "process", "hold"))
        processes = table.get("process")
        if isinstance(processes, str):
            processes = [processes]
        if (not isinstance(processes, list) or not processes
                or not all(isinstance(p, str) and p for p in processes)):
            raise ValueError(f"{name}.process: must be a program name, like \"Game.exe\"")
        holds = table.get("hold", [])
        if not isinstance(holds, list):
            raise ValueError(f"{name}.hold: must be written [[game.hold]], with two brackets")
        holds = [load_hold(f"{name}.hold {i}", h) for i, h in enumerate(holds, 1)]
        games.append(Game(name, [p.lower() for p in processes], holds))
    return games


def load_config(path):
    """Return (port or None, [PlayerConfig for each player], [Game])."""
    with open(path, "rb") as file:
        config = tomllib.load(file)
    players, used = [], {}
    for player in ("player1", "player2"):
        masks, table = {}, dict(config.get(player, {}))
        shift = table.pop("shift", None)
        for button, pin in table.items():
            where = f"{player}.{button}"
            if not is_button(button):
                raise ValueError(f"{where}: unknown button")
            if type(pin) is not int or not FIRST_PIN <= pin <= LAST_PIN:
                raise ValueError(f"{where}: pin must be {FIRST_PIN} to {LAST_PIN}")
            if pin in used:
                raise ValueError(f"{where}: pin {pin} is already used by {used[pin]}")
            used[pin] = where
            masks[button] = 1 << (pin - FIRST_PIN)
        if shift is None:
            players.append(PlayerConfig(masks))
        else:
            players.append(PlayerConfig(masks, *load_shift(player, shift, masks)))
    return config.get("port"), players, load_games(config.get("game", []))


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
        x = y = 0
        for button in buttons:
            if button in self.codes:
                self.pad.press_button(self.codes[button])
            elif button in STICK:
                dx, dy = STICK[button]
                x, y = x + dx, y + dy
        self.pad.left_trigger(255 if "LT" in buttons else 0)
        self.pad.right_trigger(255 if "RT" in buttons else 0)
        self.pad.left_joystick(x * STICK_MAX, y * STICK_MAX)
        self.pad.update()


class Hold:
    """Applies a HoldRule: after enough quick presses the button stays held,
    until it is pressed again."""

    def __init__(self, rule):
        self.rule = rule
        self.presses = deque()
        self.locked = False
        self.was_down = False

    def apply(self, buttons, now):
        button = self.rule.button
        down = button in buttons
        if down and not self.was_down:
            if self.locked:
                self.locked = False
                self.presses.clear()
            else:
                self.presses.append(now)
                while now - self.presses[0] > self.rule.seconds:
                    self.presses.popleft()
                if len(self.presses) >= self.rule.taps:
                    self.locked = True
                    self.presses.clear()
        self.was_down = down
        return buttons | {button} if self.locked else buttons


class Player:
    """Turns one player's physical buttons into the buttons their pad sends.

    The shift key sends nothing while held. A button pressed while it is held
    sends its shifted value until that button is released. Releasing the shift
    key sends it as a short tap, unless it shifted a button in the meantime.
    """

    def __init__(self, config, output):
        self.config = config
        self.output = output
        self.rules = []       # HoldRules of the game being played
        self.reset()

    def set_rules(self, rules, now):
        """Switch to another game's rules, releasing any held button."""
        self.rules = rules
        self.holds = [Hold(rule) for rule in rules]
        self.flush(now)

    def reset(self):
        """Forget everything: used when the board is lost."""
        self.holds = [Hold(rule) for rule in self.rules]
        self.held = set()     # physical buttons down
        self.sending = {}     # physical button -> button sent for it
        self.shift_used = False
        self.tap_until = 0.0
        self.sent = set()
        self.output.send(set())

    def update(self, state, now):
        held = pressed_buttons(state, self.config.masks)
        shift = self.config.shift_key
        shifting = shift in held
        if shifting and shift not in self.held:
            self.shift_used = False
            self.tap_until = 0.0
        for button in held - self.held:
            if button == shift:
                continue
            value = self.config.shifted.get(button) if shifting else None
            if value:
                self.shift_used = True
            self.sending[button] = value or button
        for button in self.held - held:
            self.sending.pop(button, None)
        if shift in self.held and not shifting and not self.shift_used:
            self.tap_until = now + TAP_S
        self.held = held
        self.flush(now)

    def flush(self, now):
        """Send the buttons if they changed, and end a finished tap."""
        buttons = set(self.sending.values())
        if now < self.tap_until:
            buttons.add(self.config.shift_key)
        for hold in self.holds:
            buttons = hold.apply(buttons, now)
        if buttons != self.sent:
            self.output.send(buttons)
            self.sent = buttons


class Players:
    def __init__(self, configs, outputs):
        self.players = [Player(c, o) for c, o in zip(configs, outputs)]
        self.game = None

    def set_game(self, game, now):
        """Use a game's rules, or none. Returns True if the game changed."""
        if game is self.game:
            return False
        self.game = game
        for number, player in enumerate(self.players, 1):
            rules = [r for r in game.holds if number in r.players] if game else []
            player.set_rules(rules, now)
        return True

    def update(self, state, now):
        for player in self.players:
            player.update(state, now)

    def flush(self, now):
        for player in self.players:
            player.flush(now)

    def reset(self):
        for player in self.players:
            player.reset()


def find_game(games, running):
    """Return the first game whose program is in `running`, or None."""
    for game in games:
        if any(process in running for process in game.processes):
            return game
    return None


def running_programs():
    return {p.info["name"].lower() for p in psutil.process_iter(["name"]) if p.info["name"]}


class GameDetector(threading.Thread):
    """Checks in the background which configured game is running."""

    def __init__(self, games, list_programs=running_programs):
        super().__init__(daemon=True)
        self.games = games
        self.list_programs = list_programs
        self.game = None

    def run(self):
        while True:
            try:
                self.game = find_game(self.games, self.list_programs())
            except Exception as error:  # keep the controllers working regardless
                print(f"Could not check the running programs: {error}", flush=True)
            time.sleep(GAME_CHECK_S)


def follow_game(players, detector, now):
    if players.set_game(detector.game, now):
        print(f"Game: {detector.game.name if detector.game else 'none detected'}", flush=True)


def find_port():
    for port in list_ports.comports():
        if (port.vid, port.pid) == MEGA_USB_ID:
            return port.device
    return None


def read_board(port, players, detector):
    """Forward messages until the board is unplugged (SerialException)."""
    # A short timeout, so a shift key tap ends on time between messages.
    with serial.Serial(port, BAUD, timeout=0.01) as board:
        print(f"Connected to {port}", flush=True)
        heard_at = time.monotonic()
        lost = False
        pending = b""
        while True:
            pending += board.readline()
            now = time.monotonic()
            if pending.endswith(b"\n"):
                state = decode(pending)
                pending = b""
                if state is not None:
                    heard_at, lost = now, False
                    players.update(state, now)
            if now - heard_at > SILENCE_S:
                if not lost:
                    players.reset()
                    lost = True
            else:
                follow_game(players, detector, now)
                players.flush(now)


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
        fixed_port, configs, games = load_config(args.config)
    except (OSError, ValueError) as error:
        sys.exit(f"Problem in {args.config}: {error}")
    players = Players(configs, make_outputs(args.print_only))
    detector = GameDetector(games)
    if games:
        detector.start()

    last_problem = None
    while True:
        port = fixed_port or find_port()
        try:
            if port is None:
                raise serial.SerialException("Mega not found, waiting for it")
            last_problem = None
            read_board(port, players, detector)
        except serial.SerialException as error:
            players.reset()
            if str(error) != last_problem:
                last_problem = str(error)
                print(last_problem, flush=True)
            time.sleep(RETRY_S)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
