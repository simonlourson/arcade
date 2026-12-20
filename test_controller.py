import tempfile
import unittest
from pathlib import Path

import controller


class FakeOutput:
    def __init__(self):
        self.sent = []

    def send(self, buttons):
        self.sent.append(buttons)


class ControllerTest(unittest.TestCase):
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

    def test_default_config_uses_every_pin_once(self):
        _, players = controller.load_config(Path(controller.__file__).with_name("arcade.toml"))
        self.assertEqual([len(p) for p in players], [12, 12])
        self.assertEqual(sum(m for p in players for m in p.values()), 0xFFFFFF)
        self.assertEqual(controller.pressed_buttons(1, players[0]), {"UP"})
        self.assertEqual(controller.pressed_buttons(1 << 23, players[1]), {"BACK"})

    def test_bad_configs_are_rejected(self):
        for text in ("[player1]\nJUMP = 22", "[player1]\nA = 21", "[player1]\nA = 46",
                     "[player1]\nA = 22\n[player2]\nA = 22"):
            with self.assertRaises(ValueError, msg=text):
                self.load(text)

    def test_only_changes_are_sent_to_the_right_player(self):
        one, two = FakeOutput(), FakeOutput()
        players = controller.Players([{"A": 1}, {"B": 2}], [one, two])
        for state in (0, 1, 1, 3, 0):
            players.apply(state)
        self.assertEqual(one.sent, [{"A"}, set()])
        self.assertEqual(two.sent, [{"B"}, set()])


if __name__ == "__main__":
    unittest.main()
