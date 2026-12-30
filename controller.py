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
# Push the left (LS_) or right (RS_) stick fully in one direction. Opposite
# directions cancel out.
DIRECTIONS = {"UP": (0, 1), "DOWN": (0, -1), "LEFT": (-1, 0), "RIGHT": (1, 0)}
STICK = {f"{stick}_{name}": (stick, step)
         for stick in ("LS", "RS") for name, step in DIRECTIONS.items()}
STICK_MAX = 32767
NOTHING = "NONE"  # remap a button to this to disable it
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
    """Pressing `press` `taps` times within `seconds` keeps `button` held,
    until one of the `until` buttons is pressed."""

    def __init__(self, button, taps, seconds, players, press=None, until=(), guide=True):
        self.button, self.taps, self.seconds, self.players = button, taps, seconds, players
        self.press = press or button
        self.until = set(until) or {self.press}
        self.guide = guide  # False: left out of the user guide


class RemapRule:
    """Makes the gamepad send another button in place of each listed one."""

    def __init__(self, buttons, players, mode=None, guide=True):
        self.buttons = buttons  # {button it would send: button it sends instead}
        self.players = players  # {1, 2}: the gamepads it applies to
        self.mode = mode        # 1 or 2: only in that mode, None: in both
        self.guide = guide      # False: left out of the user guide


class Game:
    def __init__(self, name, processes, holds, remaps=(), toggle=None, solo=None):
        self.name = name
        self.processes = processes  # lower-case program names, e.g. "cuphead.exe"
        self.holds = holds
        self.remaps = list(remaps)
        self.toggle = toggle  # button that switches between modes 1 and 2, or None
        # Single player: {right side button: button it sends to gamepad 1}, or None
        self.solo = solo


def check_keys(where, table, allowed):
    unknown = set(table) - set(allowed)
    if unknown:
        raise ValueError(f"{where}: unknown setting {', '.join(sorted(unknown))}")


def load_hold(where, table):
    check_keys(where, table, ("button", "press", "until", "taps", "seconds", "players", "guide"))
    button = table.get("button")
    press = table.get("press", button)
    until = table.get("until", press)
    if not isinstance(until, list):
        until = [until]
    if not until:
        raise ValueError(f"{where}.until: lists no buttons")
    for key, value in [("button", button), ("press", press)] + [("until", u) for u in until]:
        if not isinstance(value, str) or not is_button(value):
            raise ValueError(f"{where}.{key}: unknown button {value!r}")
    taps = table.get("taps")
    if type(taps) is not int or taps < 1:
        raise ValueError(f"{where}.taps: must be a whole number, at least 1")
    # A single press needs no time limit.
    seconds = table.get("seconds", 1 if taps == 1 else None)
    if type(seconds) not in (int, float) or seconds <= 0:
        raise ValueError(f"{where}.seconds: must be a number above 0")
    return HoldRule(button, taps, seconds, load_players(where, table), press, until,
                    load_guide(where, table))


def load_guide(where, table):
    guide = table.get("guide", True)
    if not isinstance(guide, bool):
        raise ValueError(f"{where}.guide: must be true or false")
    return guide


def load_players(where, table):
    players = table.get("players", [1, 2])
    if not isinstance(players, list) or not players or not set(players) <= {1, 2}:
        raise ValueError(f"{where}.players: must be [1], [2] or [1, 2]")
    return set(players)


def load_remap(where, table):
    buttons = {}
    for button, value in table.items():
        if button in ("players", "mode", "guide"):
            continue
        if not is_button(button):
            raise ValueError(f"{where}: unknown button {button}")
        if not isinstance(value, str) or not (is_button(value) or value == NOTHING):
            raise ValueError(f"{where}.{button}: unknown button {value!r}")
        buttons[button] = value
    if not buttons:
        raise ValueError(f"{where}: lists no buttons to remap")
    mode = table.get("mode")
    if mode is not None and (type(mode) is not int or mode not in (1, 2)):
        raise ValueError(f"{where}.mode: must be 1 or 2")
    return RemapRule(buttons, load_players(where, table), mode, load_guide(where, table))


def check_remaps(name, remaps):
    for pad, mode in ((1, 1), (1, 2), (2, 1), (2, 2)):
        seen = set()
        for remap in remaps:
            if pad in remap.players and remap.mode in (None, mode):
                twice = seen & set(remap.buttons)
                if twice:
                    raise ValueError(f"{name}.remap: {', '.join(sorted(twice))} "
                                     f"remapped twice for player {pad}")
                seen |= set(remap.buttons)


def load_toggle(where, table):
    """The button of a [game.mode] section, or None without one."""
    if table is None:
        return None
    if not isinstance(table, dict):
        raise ValueError(f"{where}: must be written [game.mode], with one bracket")
    check_keys(where, table, ("toggle",))
    toggle = table.get("toggle")
    if not isinstance(toggle, str) or not is_button(toggle):
        raise ValueError(f"{where}.toggle: unknown button {toggle!r}")
    return toggle


def load_solo(where, table):
    """The buttons of a [game.solo] section, or None without one."""
    if table is None:
        return None
    if not isinstance(table, dict) or not table:
        raise ValueError(f"{where}: must be written [game.solo], and list buttons")
    for button, value in table.items():
        if not isinstance(value, str) or not is_button(value):
            raise ValueError(f"{where}.{button}: unknown button {value!r}")
    return dict(table)


def load_games(tables):
    if not isinstance(tables, list):
        raise ValueError("games must be written [[game]], with two brackets")
    games = []
    for number, table in enumerate(tables, 1):
        name = table.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError(f"game {number}: needs a name")
        check_keys(name, table, ("name", "process", "hold", "remap", "mode", "solo"))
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
        remaps = table.get("remap", [])
        if not isinstance(remaps, list):
            raise ValueError(f"{name}.remap: must be written [[game.remap]], with two brackets")
        remaps = [load_remap(f"{name}.remap {i}", r) for i, r in enumerate(remaps, 1)]
        check_remaps(name, remaps)
        toggle = load_toggle(f"{name}.mode", table.get("mode"))
        if toggle is None and any(r.mode for r in remaps):
            raise ValueError(f"{name}.remap: mode needs a [game.mode] section")
        solo = load_solo(f"{name}.solo", table.get("solo"))
        games.append(Game(name, [p.lower() for p in processes], holds, remaps, toggle, solo))
    return games


class SwapConfig:
    """Holding `button` on both sides for `seconds` swaps the gamepads."""

    def __init__(self, button="START", seconds=3, sound=True):
        self.button = button
        self.seconds = seconds
        self.sound = sound  # True: a Windows sound, False: none, or a .wav path


def load_swap(table, players, folder):
    check_keys("swap", table, ("button", "seconds", "sound"))
    swap = SwapConfig(**table)
    if not all(swap.button in p.masks for p in players):
        raise ValueError("swap.button: must be wired for both players")
    if type(swap.seconds) not in (int, float) or swap.seconds <= 0:
        raise ValueError("swap.seconds: must be a number above 0")
    swap.sound = load_sound("swap.sound", swap.sound, folder)
    return swap


def load_sound(where, sound, folder):
    """True: a Windows sound, False: none, or the path of a .wav file."""
    if isinstance(sound, str):
        path = folder / sound
        if not path.is_file():
            raise ValueError(f"{where}: file not found: {path}")
        return path
    if not isinstance(sound, bool):
        raise ValueError(f'{where}: must be true, false or a file like "beep.wav"')
    return sound


class Config:
    def __init__(self, port, players, games, swap, mode_sound=False):
        self.port = port        # forced serial port, or None to find the Mega
        self.players = players  # [PlayerConfig] for players 1 and 2
        self.games = games      # [Game]
        self.swap = swap        # SwapConfig, or None to disable swapping
        self.mode_sound = mode_sound  # played when the mode changes


def load_config(path):
    path = Path(path)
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
    swap = config.get("swap")
    if swap is not None:
        swap = load_swap(swap, players, path.parent)
    games = load_games(config.get("game", []))
    for game in games:
        if game.toggle and game.toggle in [p.shift_key for p in players]:
            raise ValueError(f"{game.name}.mode.toggle: cannot be a shift key")
        unwired = set(game.solo or ()) - set(players[1].masks)
        if unwired:
            raise ValueError(f"{game.name}.solo: not one of player2's buttons: "
                             f"{', '.join(sorted(unwired))}")
    mode = config.get("mode", {"sound": False})
    check_keys("mode", mode, ("sound",))
    mode_sound = load_sound("mode.sound", mode.get("sound", True), path.parent)
    return Config(config.get("port"), players, games, swap, mode_sound)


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
        sticks = {"LS": [0, 0], "RS": [0, 0]}
        for button in buttons:
            if button in self.codes:
                self.pad.press_button(self.codes[button])
            elif button in STICK:
                stick, (dx, dy) = STICK[button]
                sticks[stick][0] += dx
                sticks[stick][1] += dy
        self.pad.left_trigger(255 if "LT" in buttons else 0)
        self.pad.right_trigger(255 if "RT" in buttons else 0)
        self.pad.left_joystick(*(axis * STICK_MAX for axis in sticks["LS"]))
        self.pad.right_joystick(*(axis * STICK_MAX for axis in sticks["RS"]))
        self.pad.update()


class SharedOutput:
    """Lets both sides drive one gamepad: it gets the buttons of either."""

    def __init__(self, output):
        self.output = output
        self.parts = []
        self.sent = set()

    def part(self):
        """A new output for one side."""
        part = OutputPart(self)
        self.parts.append(part)
        return part

    def update(self):
        buttons = set().union(*(part.buttons for part in self.parts))
        if buttons != self.sent:
            self.output.send(buttons)
            self.sent = buttons


class OutputPart:
    def __init__(self, shared):
        self.shared = shared
        self.buttons = set()

    def send(self, buttons):
        self.buttons = set(buttons)
        self.shared.update()


class Hold:
    """Follows a HoldRule: says whether its button is being kept held."""

    def __init__(self, rule):
        self.rule = rule
        self.presses = deque()
        self.locked = False
        self.before = set()

    def update(self, buttons, now):
        new = buttons - self.before
        self.before = set(buttons)
        if self.locked:
            if new & self.rule.until:
                self.locked = False
        elif self.rule.press in new:
            self.presses.append(now)
            while now - self.presses[0] > self.rule.seconds:
                self.presses.popleft()
            if len(self.presses) >= self.rule.taps:
                self.locked = True
                self.presses.clear()
        return self.locked


class Player:
    """Turns one player's physical buttons into the buttons their pad sends.

    The shift key sends nothing while held. A button pressed while it is held
    sends its shifted value until that button is released. Releasing the shift
    key sends it as a short tap, unless it shifted a button in the meantime.
    """

    def __init__(self, config, output, pad):
        self.config = config
        self.output = output
        self.pad = pad        # number of the gamepad this player drives
        self.rules = []       # HoldRules of the game being played
        self.remap = {}       # {button: button sent instead} for that game
        self.sent = set()     # buttons the gamepad has now
        self.toggle = None    # button that switches the game's mode
        self.reset()

    def set_rules(self, rules, now, remap=None):
        """Switch to another game's rules, releasing any held button."""
        self.rules = rules
        remap = remap or {}
        if remap != self.remap:
            # A held button would turn into another one: ignore it until released.
            self.ignore_held()
        self.remap = remap
        self.holds = [Hold(rule) for rule in rules]
        self.flush(now)

    def ignore_held(self):
        """Ignore the buttons held now until they are released."""
        self.sending = {}
        self.shift_used = True  # no shift key tap on release
        self.tap_until = 0.0

    def reset(self):
        """Forget everything: used when the board is lost."""
        self.holds = [Hold(rule) for rule in self.rules]
        self.held = set()     # physical buttons down
        self.sending = {}     # physical button -> button sent for it
        self.shift_used = False
        self.tap_until = 0.0
        if self.sent:
            self.output.send(set())
            self.sent = set()

    def update(self, state, now):
        """Returns True if the mode toggle was just pressed."""
        toggled = False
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
            value = value or button
            if value == self.toggle:
                toggled = True  # the toggle itself is not sent to the game
            else:
                self.sending[button] = value
        for button in self.held - held:
            self.sending.pop(button, None)
        if shift in self.held and not shifting and not self.shift_used:
            self.tap_until = now + TAP_S
        self.held = held
        self.flush(now)
        return toggled

    def flush(self, now):
        """Send the buttons if they changed, and end a finished tap."""
        buttons = set(self.sending.values())
        if now < self.tap_until:
            buttons.add(self.config.shift_key)
        # Each button is remapped once: with LB = "LT" and RB = "LB", RB sends LB.
        buttons = {self.remap.get(button, button) for button in buttons} - {NOTHING}
        # Every rule sees the real presses, not what other rules keep held.
        buttons |= {hold.rule.button for hold in self.holds if hold.update(buttons, now)}
        if buttons != self.sent:
            self.output.send(buttons)
            self.sent = buttons


class Players:
    def __init__(self, configs, outputs, swap=None, on_swap=None, on_mode=None):
        self.players = [Player(c, o, pad)
                        for pad, (c, o) in enumerate(zip(configs, outputs), 1)]
        self.game = None
        self.mode = 1             # 1 or 2, the same for both players
        self.on_mode = on_mode    # called after a mode change
        self.state = 0            # the board's last message
        self.normal = None        # what to restore after a single player game
        self.swap = swap          # SwapConfig or None
        self.on_swap = on_swap    # called after a swap, e.g. to play a sound
        self.swap_since = None    # when both swap buttons were pressed
        self.swap_armed = True    # False until both are released after a swap

    def rules_for(self, pad):
        return [r for r in self.game.holds if pad in r.players] if self.game else []

    def remap_for(self, pad):
        remap = {}
        for rule in self.game.remaps if self.game else []:
            if pad in rule.players and rule.mode in (None, self.mode):
                remap.update(rule.buttons)
        return remap

    def apply_rules(self, player, now):
        if self.normal and player is self.players[1]:
            player.toggle = None
            player.set_rules([], now, self.game.solo)
            return
        player.toggle = self.game.toggle if self.game else None
        player.set_rules(self.rules_for(player.pad), now, self.remap_for(player.pad))

    def set_game(self, game, now):
        """Use a game's rules, or none. Returns True if the game changed."""
        if game is self.game:
            return False
        if self.normal:
            self.leave_solo()
        self.game = game
        self.mode = 1
        if game and game.solo:
            self.enter_solo(game.solo)
        for player in self.players:
            self.apply_rules(player, now)
        return True

    def release(self):
        """Release both gamepads, and ignore the buttons held now."""
        for player in self.players:
            player.output.send(set())
            player.ignore_held()
            player.sent = set()

    def enter_solo(self, solo):
        """Both sides drive gamepad 1, the right one with the `solo` buttons only.
        The left side is the main one, even if the sides were swapped."""
        self.release()
        one, two = self.players
        self.normal = (one.output, one.pad, two.output, two.pad, two.config)
        shared = SharedOutput(one.output if one.pad == 1 else two.output)
        one.output, one.pad, two.output = shared.part(), 1, shared.part()
        two.config = PlayerConfig({b: two.config.masks[b] for b in solo})
        two.held = pressed_buttons(self.state, two.config.masks)

    def leave_solo(self):
        self.release()
        one, two = self.players
        one.output, one.pad, two.output, two.pad, two.config = self.normal
        self.normal = None
        two.held = pressed_buttons(self.state, two.config.masks)

    def update(self, state, now):
        self.state = state
        for player in self.players:
            if player.update(state, now):
                self.toggle_mode(now)
        self.check_swap(state, now)

    def toggle_mode(self, now):
        self.mode = 3 - self.mode
        for player in self.players:
            self.apply_rules(player, now)
        if self.on_mode:
            self.on_mode(self.mode)

    def check_swap(self, state, now):
        if self.swap is None or len(self.players) != 2 or self.normal:
            return
        if not all(state & p.config.masks[self.swap.button] for p in self.players):
            self.swap_since = None
            self.swap_armed = True
        elif not self.swap_armed:
            pass
        elif self.swap_since is None:
            self.swap_since = now
        elif now - self.swap_since >= self.swap.seconds:
            self.swap_since = None
            self.swap_armed = False
            self.swap_pads(now)

    def swap_pads(self, now):
        """Each player now drives the other's gamepad."""
        for player in self.players:
            player.output.send(set())
        one, two = self.players
        one.output, two.output = two.output, one.output
        one.pad, two.pad = two.pad, one.pad
        for player in self.players:
            player.ignore_held()
            player.sent = set()
            self.apply_rules(player, now)
        if self.on_swap:
            self.on_swap(self.players)

    def flush(self, now):
        for player in self.players:
            player.flush(now)

    def reset(self):
        self.state = 0
        self.swap_since = None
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


def play_sound(sound):
    import winsound
    try:
        if sound is True:
            winsound.PlaySound("SystemExclamation", winsound.SND_ALIAS | winsound.SND_ASYNC)
        elif sound:
            flags = winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT
            winsound.PlaySound(str(sound), flags)
    except RuntimeError as error:
        print(f"Could not play the sound: {error}", flush=True)


def announce_swap(sound):
    def on_swap(players):
        pads = ", ".join(f"player {n} drives pad {p.pad}" for n, p in enumerate(players, 1))
        print(f"Swapped: {pads}", flush=True)
        play_sound(sound)
    return on_swap


def announce_mode(sound):
    def on_mode(mode):
        print(f"Mode {mode}", flush=True)
        play_sound(sound)
    return on_mode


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
        config = load_config(args.config)
    except (OSError, ValueError) as error:
        sys.exit(f"Problem in {args.config}: {error}")
    on_swap = announce_swap(config.swap.sound) if config.swap else None
    players = Players(config.players, make_outputs(args.print_only), config.swap, on_swap,
                      announce_mode(config.mode_sound))
    detector = GameDetector(config.games)
    if config.games:
        detector.start()

    last_problem = None
    while True:
        port = config.port or find_port()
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
