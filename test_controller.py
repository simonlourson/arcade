import tempfile
import unittest
from pathlib import Path

import controller
from controller import TAP_S, PlayerConfig

BACK, RB, A = 1, 2, 4  # bits of the Mega's state in the player tests


class FakeOutput:
    def __init__(self):
        self.sent = []

    def send(self, buttons):
        self.sent.append(buttons)


def make_player(shift=True):
    masks = {"BACK": BACK, "RB": RB, "A": A}
    config = PlayerConfig(masks, "BACK", {"RB": "RT"}) if shift else PlayerConfig(masks)
    output = FakeOutput()
    player = controller.Player(config, output)
    output.sent.clear()  # drop the release sent on start
    return player, output.sent


class ConfigTest(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.toml"
            path.write_text(text)
            return controller.load_config(path)

    def test_decode(self):
        self.assertEqual(controller.decode(b"S000001\n"), 1)
        self.assertEqual(controller.decode(b"S800000\r\n"), 1 << 23)
        for bad in (b"", b"S000001", b"S00001\n", b"000001\n", b"S00S000001\n"):
            self.assertIsNone(controller.decode(bad), bad)

    def test_default_config(self):
        _, players = controller.load_config(Path(controller.__file__).with_name("arcade.toml"))
        self.assertEqual([len(p.masks) for p in players], [12, 12])
        self.assertEqual(sum(m for p in players for m in p.masks.values()), 0xFFFFFF)
        self.assertEqual(controller.pressed_buttons(1, players[0].masks), {"UP"})
        self.assertEqual(controller.pressed_buttons(1 << 23, players[1].masks), {"BACK"})
        for p in players:
            self.assertEqual(p.shift_key, "BACK")
            self.assertEqual(p.shifted, {"LB": "LT", "RB": "RT", "UP": "LS_UP", "DOWN": "LS_DOWN",
                                         "LEFT": "LS_LEFT", "RIGHT": "LS_RIGHT"})

    def test_shift_section_is_optional(self):
        _, players = self.load("[player1]\nBACK = 22")
        self.assertIsNone(players[0].shift_key)

    def test_bad_configs_are_rejected(self):
        pins = "[player1]\nBACK = 22\nRB = 23\n[player1.shift]\n"
        for text in ("[player1]\nJUMP = 22", "[player1]\nA = 21", "[player1]\nA = 46",
                     "[player1]\nA = 22\n[player2]\nA = 22",
                     pins + 'RB = "RT"',                    # no key
                     pins + 'key = "A"',                    # key not wired
                     pins + 'key = "BACK"\nBACK = "RT"',    # shifts itself
                     pins + 'key = "BACK"\nRB = "JUMP"',    # unknown value
                     pins + 'key = "BACK"\nA = "RT"',       # button not wired
                     pins + 'key = "BACK"\nRB = 1'):
            with self.assertRaises(ValueError, msg=text):
                self.load(text)


class ShiftTest(unittest.TestCase):
    def test_shift_alone_is_tapped_on_release(self):
        player, sent = make_player()
        player.update(BACK, 0.0)
        self.assertEqual(sent, [])
        player.update(0, 1.0)
        player.flush(1.0 + TAP_S / 2)
        player.flush(1.0 + TAP_S)
        self.assertEqual(sent, [{"BACK"}, set()])

    def test_shifted_button_replaces_the_tap(self):
        player, sent = make_player()
        for state, now in ((BACK, 0), (BACK | RB, 1), (RB, 2), (0, 3)):
            player.update(state, now)
        player.flush(10)
        self.assertEqual(sent, [{"RT"}, set()])

    def test_shift_and_button_in_the_same_message(self):
        player, sent = make_player()
        player.update(BACK | RB, 0)
        player.update(0, 1)
        player.flush(10)
        self.assertEqual(sent, [{"RT"}, set()])

    def test_unshifted_button_keeps_the_tap(self):
        player, sent = make_player()
        for state, now in ((BACK, 0), (BACK | A, 1), (BACK, 2), (0, 3)):
            player.update(state, now)
        player.flush(3 + TAP_S)
        self.assertEqual(sent, [{"A"}, set(), {"BACK"}, set()])

    def test_button_held_before_shift_is_not_shifted(self):
        player, sent = make_player()
        for state, now in ((RB, 0), (RB | BACK, 1), (BACK, 2), (0, 3)):
            player.update(state, now)
        player.flush(3 + TAP_S)
        self.assertEqual(sent, [{"RB"}, set(), {"BACK"}, set()])

    def test_shift_used_once_does_not_tap_next_time(self):
        player, sent = make_player()
        for state, now in ((BACK, 0), (BACK | RB, 1), (0, 2), (BACK, 3), (0, 4)):
            player.update(state, now)
        player.flush(4 + TAP_S)
        self.assertEqual(sent, [{"RT"}, set(), {"BACK"}, set()])

    def test_reset_while_shift_is_held_sends_no_tap(self):
        player, sent = make_player()
        player.update(BACK, 0)
        player.reset()
        player.update(0, 1)
        player.flush(1 + TAP_S / 2)
        self.assertEqual(sent, [set()])

    def test_without_shift_back_is_a_normal_button(self):
        player, sent = make_player(shift=False)
        for state, now in ((BACK, 0), (BACK | RB, 1), (0, 2)):
            player.update(state, now)
        self.assertEqual(sent, [{"BACK"}, {"BACK", "RB"}, set()])

    def test_players_get_their_own_buttons(self):
        one, two = FakeOutput(), FakeOutput()
        players = controller.Players([PlayerConfig({"A": 1}), PlayerConfig({"B": 2})], [one, two])
        for state in (0, 1, 1, 3, 0):
            players.update(state, 0)
        self.assertEqual(one.sent, [set(), {"A"}, set()])
        self.assertEqual(two.sent, [set(), {"B"}, set()])


class FakePad:
    def reset(self):
        self.buttons, self.triggers, self.stick = set(), (0, 0), (0, 0)

    def press_button(self, code):
        self.buttons.add(code)

    def left_trigger(self, value):
        self.triggers = (value, self.triggers[1])

    def right_trigger(self, value):
        self.triggers = (self.triggers[0], value)

    def left_joystick(self, x, y):
        self.stick = (x, y)

    def update(self):
        pass


class FakeVgamepad:
    class XUSB_BUTTON:
        def __getattr__(self, name):
            return name.removeprefix("XUSB_GAMEPAD_")

    XUSB_BUTTON = XUSB_BUTTON()
    VX360Gamepad = FakePad


class GamepadOutputTest(unittest.TestCase):
    def send(self, buttons):
        output = controller.GamepadOutput(FakeVgamepad)
        output.send(buttons)
        pad = output.pad
        return pad.buttons, pad.triggers, pad.stick

    def test_buttons_triggers_and_stick(self):
        full = controller.STICK_MAX
        self.assertEqual(self.send({"A", "UP", "RT"}), ({"A", "DPAD_UP"}, (0, 255), (0, 0)))
        self.assertEqual(self.send({"LS_UP"}), (set(), (0, 0), (0, full)))
        self.assertEqual(self.send({"LS_DOWN", "LS_LEFT"}), (set(), (0, 0), (-full, -full)))
        self.assertEqual(self.send({"LS_LEFT", "LS_RIGHT", "LS"}), ({"LEFT_THUMB"}, (0, 0), (0, 0)))
        self.assertEqual(self.send(set()), (set(), (0, 0), (0, 0)))

    def test_shifted_directions_move_the_stick(self):
        _, configs = controller.load_config(Path(controller.__file__).with_name("arcade.toml"))
        pad = FakeOutput()
        player = controller.Player(configs[0], pad)
        up, back = configs[0].masks["UP"], configs[0].masks["BACK"]
        for state, now in ((up, 0), (0, 1), (back, 2), (back | up, 3), (back, 4), (0, 5)):
            player.update(state, now)
        player.flush(10)
        self.assertEqual(pad.sent, [set(), {"UP"}, set(), {"LS_UP"}, set()])


if __name__ == "__main__":
    unittest.main()
