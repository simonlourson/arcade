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
    player = controller.Player(config, output, 1)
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
        players = controller.load_config(Path(controller.__file__).with_name("arcade.toml")).players
        self.assertEqual([len(p.masks) for p in players], [12, 12])
        self.assertEqual(sum(m for p in players for m in p.masks.values()), 0xFFFFFF)
        self.assertEqual(controller.pressed_buttons(1, players[0].masks), {"UP"})
        self.assertEqual(controller.pressed_buttons(1 << 23, players[1].masks), {"START"})
        for p in players:
            self.assertEqual(p.shift_key, "BACK")
            self.assertEqual(p.shifted, {"LB": "LT", "RB": "RT", "X": "LS", "Y": "RS", "START": "GUIDE",
                                         "UP": "LS_UP", "DOWN": "LS_DOWN",
                                         "LEFT": "LS_LEFT", "RIGHT": "LS_RIGHT"})

    def test_shift_section_is_optional(self):
        players = self.load("[player1]\nBACK = 22").players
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
        self.assertEqual(sent, [])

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
        self.assertEqual(one.sent, [{"A"}, set()])
        self.assertEqual(two.sent, [{"B"}, set()])

    def test_reset_releases_only_what_was_pressed(self):
        player, sent = make_player()
        player.reset()
        self.assertEqual(sent, [])
        player.update(A, 0)
        player.reset()
        player.reset()
        self.assertEqual(sent, [{"A"}, set()])


class GameConfigTest(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.toml"
            path.write_text(text)
            return controller.load_config(path).games

    def test_default_config_has_cuphead(self):
        games = controller.load_config(Path(controller.__file__).with_name("arcade.toml")).games
        cuphead = controller.find_game(games, {"explorer.exe", "cuphead.exe"})
        self.assertEqual((cuphead.name, cuphead.processes), ("Cuphead", ["cuphead.exe"]))
        hold = cuphead.holds[0]
        self.assertEqual((hold.button, hold.taps, hold.seconds, hold.players), ("Y", 5, 1.5, {1, 2}))

    def test_default_config_has_raptor(self):
        games = controller.load_config(Path(controller.__file__).with_name("arcade.toml")).games
        raptor = controller.find_game(games, {"raptor.exe"})
        hold = raptor.holds[0]
        self.assertEqual((hold.button, hold.taps, hold.seconds, hold.players), ("A", 5, 1.5, {1, 2}))

    def test_default_config_has_kingdom(self):
        games = controller.load_config(Path(controller.__file__).with_name("arcade.toml")).games
        kingdom = controller.find_game(games, {"kingdomtwocrowns.exe"})
        self.assertEqual(kingdom.name, "Kingdom Two Crowns")
        down = kingdom.remaps[1]
        self.assertEqual((down.buttons, down.players, down.mode), ({"DOWN": "NONE"}, {1, 2}, 2))
        self.assertEqual(kingdom.toggle, "LS_DOWN")
        remap = kingdom.remaps[0]
        self.assertEqual((remap.buttons, remap.players), ({"LB": "LT", "RB": "LB"}, {1, 2}))
        self.assertEqual([(h.button, h.press, h.until, h.taps) for h in kingdom.holds],
                         [("LEFT", "LS_LEFT", {"RIGHT", "LS_RIGHT"}, 1),
                          ("RIGHT", "LS_RIGHT", {"LEFT", "LS_LEFT"}, 1)])

    def test_remaps(self):
        games = self.load('[[game]]\nname = "G"\nprocess = "G.exe"\n'
                          '[[game.remap]]\nX = "Y"\n'
                          '[[game.remap]]\nA = "B"\nplayers = [2]\n'
                          '[[game.remap]]\nA = "LT"\nplayers = [1]')
        self.assertEqual([(r.buttons, r.players) for r in games[0].remaps],
                         [({"X": "Y"}, {1, 2}), ({"A": "B"}, {2}), ({"A": "LT"}, {1})])

    def test_rules_can_be_left_out_of_the_guide(self):
        game = self.load('[[game]]\nname = "G"\nprocess = "G.exe"\n'
                         '[[game.remap]]\nX = "Y"\nguide = false\n'
                         '[[game.hold]]\nbutton = "A"\ntaps = 1')[0]
        self.assertEqual((game.remaps[0].guide, game.holds[0].guide), (False, True))
        self.assertEqual(game.remaps[0].buttons, {"X": "Y"})

    def test_games_are_optional(self):
        self.assertEqual(self.load("[player1]\nA = 22"), [])

    def test_several_programs_and_one_player(self):
        games = self.load('[[game]]\nname = "G"\nprocess = ["A.exe", "B.EXE"]\n'
                          '[[game.hold]]\nbutton = "RT"\ntaps = 2\nseconds = 1\nplayers = [2]')
        self.assertEqual(games[0].processes, ["a.exe", "b.exe"])
        self.assertEqual(games[0].holds[0].players, {2})
        self.assertIs(controller.find_game(games, {"b.exe"}), games[0])
        self.assertIsNone(controller.find_game(games, {"c.exe"}))

    def test_bad_games_are_rejected(self):
        game = '[[game]]\nname = "G"\nprocess = "G.exe"\n'
        hold = game + '[[game.hold]]\nbutton = "X"\ntaps = 5\nseconds = 1.5\n'
        for text in ('[game]\nname = "G"\nprocess = "G.exe"',     # one bracket
                     '[[game]]\nprocess = "G.exe"',                # no name
                     '[[game]]\nname = "G"',                       # no process
                     game + 'speed = 2',                           # unknown setting
                     game + '[game.hold]\nbutton = "X"',           # one bracket
                     hold.replace('"X"', '"FIRE"'),
                     hold.replace("taps = 5", "taps = 0"),
                     hold.replace("seconds = 1.5\n", ""),
                     hold + 'press = "FIRE"',
                     hold + 'until = ["FIRE"]',
                     hold + "until = []",
                     hold.replace("taps = 5", "taps = 2.5"),
                     hold.replace("seconds = 1.5", "seconds = 0"),
                     hold + "players = [3]",
                     hold + "turbo = true",
                     hold + "guide = 0",
                     game + '[game.remap]\nX = "Y"',          # one bracket
                     game + '[[game.remap]]\nFIRE = "Y"',
                     game + '[[game.remap]]\nX = "FIRE"',
                     game + '[[game.remap]]\nX = 3',
                     game + '[[game.remap]]\nplayers = [1]',  # no buttons
                     game + '[[game.remap]]\nX = "Y"\nplayers = [3]',
                     game + '[[game.remap]]\nX = "Y"\n[[game.remap]]\nX = "A"\nplayers = [2]',
                     game + '[[game.remap]]\nX = "Y"\nmode = 2',        # no [game.mode]
                     game + '[game.mode]\n',                            # no toggle
                     game + '[game.mode]\ntoggle = "FIRE"',
                     game + '[game.mode]\ntoggle = "X"\nplayers = [1]',
                     game + '[[game.mode]]\ntoggle = "X"',
                     game + '[game.mode]\ntoggle = "X"\n[[game.remap]]\nA = "B"\nmode = 3',
                     game + '[game.mode]\ntoggle = "X"\n[[game.remap]]\nA = "B"\n'
                            '[[game.remap]]\nA = "Y"\nmode = 2'):
            with self.assertRaises(ValueError, msg=text):
                self.load(text)


def make_hold_player(players=(1, 2), seconds=1.0):
    rule = controller.HoldRule("X", 3, seconds, set(players))
    game = controller.Game("G", ["g.exe"], [rule])
    outputs = [FakeOutput(), FakeOutput()]
    group = controller.Players([PlayerConfig({"X": 1, "BACK": 2}, "BACK", {"X": "RT"}),
                                PlayerConfig({"X": 4})], outputs)
    group.set_game(game, 0)
    for output in outputs:
        output.sent.clear()
    return group, outputs, game


def presses(group, times, state=1):
    for t in times:
        group.update(state, t)
        group.update(0, t + 0.05)


class HoldTest(unittest.TestCase):
    def test_quick_presses_lock_until_pressed_again(self):
        group, (one, _), _ = make_hold_player()
        presses(group, (0.0, 0.2, 0.4))
        self.assertEqual(one.sent, [{"X"}, set(), {"X"}, set(), {"X"}])  # still held
        group.update(0, 5)
        self.assertEqual(one.sent[-1], {"X"})
        group.update(1, 6)       # press again: unlocked, but held by the finger
        group.update(0, 6.05)
        self.assertEqual(one.sent[-1], set())
        self.assertEqual(len(one.sent), 6)

    def test_slow_presses_do_not_lock(self):
        group, (one, _), _ = make_hold_player()
        presses(group, (0.0, 0.6, 1.2, 1.8))
        self.assertEqual(one.sent[-1], set())

    def test_unlocking_press_does_not_count_towards_a_new_lock(self):
        group, (one, _), _ = make_hold_player()
        presses(group, (0.0, 0.1, 0.2))        # lock
        presses(group, (0.3, 0.4))             # unlock, then 1 press
        self.assertEqual(one.sent[-1], set())
        presses(group, (0.5, 0.6))             # presses 2 and 3: lock again
        self.assertEqual(one.sent[-1], {"X"})

    def test_players_count_separately(self):
        group, (one, two), _ = make_hold_player()
        presses(group, (0.0, 0.1), state=1)
        presses(group, (0.2,), state=4)
        self.assertEqual((one.sent[-1], two.sent[-1]), (set(), set()))
        presses(group, (0.3, 0.4), state=4)
        self.assertEqual((one.sent[-1], two.sent[-1]), (set(), {"X"}))

    def test_rule_limited_to_one_player(self):
        group, (one, two), _ = make_hold_player(players=(2,))
        presses(group, (0.0, 0.1, 0.2))
        self.assertEqual(one.sent[-1], set())

    def test_rule_uses_the_shifted_button(self):
        group, (one, _), _ = make_hold_player()
        # X pressed with BACK held sends RT, so it does not count as X.
        for t in (0.0, 0.1, 0.2):
            group.update(2 | 1, t)
            group.update(2, t + 0.05)
        self.assertEqual(one.sent[-1], set())

    def test_leaving_the_game_releases(self):
        group, (one, _), game = make_hold_player()
        presses(group, (0.0, 0.1, 0.2))
        self.assertFalse(group.set_game(game, 1))  # same game: nothing changes
        self.assertTrue(group.set_game(None, 1))
        self.assertEqual(one.sent[-1], set())
        presses(group, (2.0, 2.1, 2.2))
        self.assertEqual(one.sent[-1], set())

    def test_losing_the_board_releases(self):
        group, (one, _), _ = make_hold_player()
        presses(group, (0.0, 0.1, 0.2))
        group.reset()
        group.update(0, 1)
        self.assertEqual(one.sent[-1], set())


class KingdomHoldTest(unittest.TestCase):
    def setUp(self):
        config = controller.load_config(Path(controller.__file__).with_name("arcade.toml"))
        self.masks = config.players[0].masks
        outputs = [FakeOutput(), FakeOutput()]
        self.group = controller.Players(config.players, outputs)
        self.group.set_game(controller.find_game(config.games, {"kingdomtwocrowns.exe"}), 0)
        self.sent = outputs[0].sent

    def press(self, *buttons):
        """Press these together, then release them. Returns what stays held."""
        self.group.update(sum(self.masks[b] for b in buttons), 1)
        self.group.update(0, 1)
        self.group.flush(10)
        return self.sent[-1]

    def test_shifted_direction_holds_until_the_other_one(self):
        self.assertEqual(self.press("BACK", "LEFT"), {"LEFT"})
        self.assertEqual(self.press("LEFT"), {"LEFT"})
        self.assertEqual(self.press("BACK", "LEFT"), {"LEFT"})
        self.assertEqual(self.press("RIGHT"), set())
        self.assertEqual(self.press("BACK", "RIGHT"), {"RIGHT"})
        self.assertEqual(self.press("LEFT"), set())

    def test_shifted_other_direction_turns_around(self):
        self.press("BACK", "LEFT")
        self.assertEqual(self.press("BACK", "RIGHT"), {"RIGHT"})
        self.assertEqual(self.press("BACK", "LEFT"), {"LEFT"})

    def test_plain_direction_does_not_hold(self):
        self.press("BACK", "LEFT")
        self.press("RIGHT")
        for _ in range(6):
            self.assertEqual(self.press("LEFT"), set())


LB1, RB1, BACK1 = 1, 2, 4  # bits of the Mega's state in the remap tests


def make_remap(remaps, holds=()):
    outputs = [FakeOutput(), FakeOutput()]
    group = controller.Players(
        [PlayerConfig({"LB": LB1, "RB": RB1, "BACK": BACK1}, "BACK", {"RB": "RT"}),
         PlayerConfig({"LB": 8, "RB": 16})], outputs)
    group.set_game(controller.Game("G", ["g.exe"], list(holds), remaps), 0)
    for output in outputs:
        output.sent.clear()
    return group, outputs


class RemapTest(unittest.TestCase):
    KINGDOM = controller.RemapRule({"LB": "LT", "RB": "LB"}, {1, 2})

    def test_each_button_is_remapped_once(self):
        group, (one, two) = make_remap([self.KINGDOM])
        group.update(LB1, 0)
        self.assertEqual(one.sent[-1], {"LT"})
        group.update(RB1, 0.1)
        self.assertEqual(one.sent[-1], {"LB"})   # not LT
        group.update(LB1 | RB1, 0.2)
        self.assertEqual(one.sent[-1], {"LT", "LB"})
        group.update(8 | 16, 0.3)
        self.assertEqual(two.sent[-1], {"LT", "LB"})

    def test_shifted_buttons_are_remapped_after_shift(self):
        group, (one, _) = make_remap([controller.RemapRule({"RT": "A", "RB": "X"}, {1})])
        group.update(BACK1, 0)
        group.update(BACK1 | RB1, 0.05)
        self.assertEqual(one.sent[-1], {"A"})
        group.update(0, 0.1)
        group.update(RB1, 0.2)
        self.assertEqual(one.sent[-1], {"X"})

    def test_rule_limited_to_one_player(self):
        group, (one, two) = make_remap([controller.RemapRule({"LB": "Y"}, {2})])
        group.update(LB1 | 8, 0)
        self.assertEqual((one.sent[-1], two.sent[-1]), ({"LB"}, {"Y"}))

    def test_hold_uses_the_remapped_button(self):
        hold = controller.HoldRule("LT", 2, 1.0, {1, 2})
        group, (one, _) = make_remap([self.KINGDOM], [hold])
        for t in (0.0, 0.2):
            group.update(LB1, t)
            group.update(0, t + 0.1)
        self.assertEqual(one.sent[-1], {"LT"})

    def test_leaving_the_game_restores_the_buttons(self):
        group, (one, _) = make_remap([self.KINGDOM])
        group.update(LB1, 0)
        group.set_game(None, 0.1)
        self.assertEqual(one.sent[-1], set())  # LT is released, not kept
        group.update(0, 0.2)
        group.update(LB1, 0.3)
        self.assertEqual(one.sent[-1], {"LB"})

    def test_remap_follows_the_pad_after_a_swap(self):
        swap = controller.SwapConfig("LB", 3)
        outputs = [FakeOutput(), FakeOutput()]
        group = controller.Players([PlayerConfig({"LB": LB1, "RB": RB1}),
                                    PlayerConfig({"LB": 8, "RB": 16})], outputs, swap)
        group.set_game(controller.Game("G", ["g.exe"], [],
                                       [controller.RemapRule({"RB": "A"}, {1})]), 0)
        for state, t in ((LB1 | 8, 0), (LB1 | 8, 3), (0, 4)):
            group.update(state, t)
        group.update(RB1 | 16, 5)          # player 1 now drives pad two
        self.assertEqual(outputs[1].sent[-1], {"RB"})
        self.assertEqual(outputs[0].sent[-1], {"A"})


class ModeTest(unittest.TestCase):
    def setUp(self):
        config = controller.load_config(Path(controller.__file__).with_name("arcade.toml"))
        self.one, self.two = (p.masks for p in config.players)
        self.outputs = [FakeOutput(), FakeOutput()]
        self.modes = []
        self.group = controller.Players(config.players, self.outputs, config.swap,
                                        on_mode=self.modes.append)
        self.kingdom = controller.find_game(config.games, {"kingdomtwocrowns.exe"})
        self.group.set_game(self.kingdom, 0)

    def press(self, masks, *buttons):
        """Press these together. Returns what each gamepad has, then releases."""
        self.group.update(sum(masks[b] for b in buttons), 1)
        sent = [o.sent[-1] if o.sent else set() for o in self.outputs]
        self.group.update(0, 1)
        self.group.flush(10)
        return sent

    def test_either_player_switches_both(self):
        self.assertEqual(self.press(self.one, "DOWN"), [{"DOWN"}, set()])
        self.assertEqual(self.press(self.two, "BACK", "DOWN"), [set(), set()])  # not sent
        self.assertEqual(self.press(self.one, "DOWN"), [set(), set()])
        self.assertEqual(self.press(self.two, "DOWN"), [set(), set()])
        self.press(self.one, "BACK", "DOWN")
        self.assertEqual(self.press(self.two, "DOWN"), [set(), {"DOWN"}])
        self.assertEqual(self.modes, [2, 1])

    def test_switches_again_while_back_stays_held(self):
        back, down = self.one["BACK"], self.one["DOWN"]
        for state in (back, back | down, back, back | down, 0):
            self.group.update(state, 1)
        self.group.flush(10)
        self.assertEqual(self.modes, [2, 1])
        self.assertEqual(self.outputs[0].sent, [])  # not even a BACK tap

    def test_switching_releases_a_walk_lock(self):
        self.press(self.one, "BACK", "LEFT")
        self.assertEqual(self.outputs[0].sent[-1], {"LEFT"})
        self.press(self.two, "BACK", "DOWN")
        self.assertEqual(self.outputs[0].sent[-1], set())

    def test_leaving_the_game_returns_to_mode_1(self):
        self.press(self.one, "BACK", "DOWN")
        self.group.set_game(None, 1)
        self.assertEqual(self.press(self.one, "BACK", "DOWN")[0], {"LS_DOWN"})
        self.group.set_game(self.kingdom, 1)
        self.assertEqual(self.press(self.one, "DOWN")[0], {"DOWN"})

    def test_mode_survives_a_lost_board_and_a_swap(self):
        self.press(self.one, "BACK", "DOWN")
        self.group.reset()
        self.group.swap_pads(1)
        self.assertEqual(self.press(self.one, "DOWN"), [set(), set()])
        self.assertEqual(self.group.mode, 2)


class SoloTest(unittest.TestCase):
    def setUp(self):
        config = controller.load_config(Path(controller.__file__).with_name("arcade.toml"))
        self.one, self.two = (p.masks for p in config.players)
        self.outputs = [FakeOutput(), FakeOutput()]
        self.group = controller.Players(config.players, self.outputs, config.swap)
        self.games = config.games
        self.game = controller.find_game(config.games, {"deadcells.exe"})

    def hold(self, one=(), two=(), now=1):
        """Hold exactly these buttons. Returns what each gamepad has."""
        state = sum(self.one[b] for b in one) | sum(self.two[b] for b in two)
        self.group.update(state, now)
        return [o.sent[-1] if o.sent else set() for o in self.outputs]

    def test_both_single_player_games_are_configured(self):
        for process in ("blasphemous.exe", "deadcells.exe"):
            game = controller.find_game(self.games, {process})
            self.assertEqual((game.solo["UP"], game.solo["LB"], game.remaps), ("RS_UP", "LT", []))

    def test_both_sides_drive_gamepad_1(self):
        self.group.set_game(self.game, 0)
        self.assertEqual(self.hold(one=["A"], two=["UP", "LB"]), [{"A", "RS_UP", "LT"}, set()])
        self.assertEqual(self.hold(two=["RB"]), [{"RT"}, set()])
        self.assertEqual(self.hold(), [set(), set()])

    def test_the_same_button_from_both_sides_stays_held(self):
        self.group.set_game(self.game, 0)
        self.hold(one=["BACK", "RB"], two=["RB"])              # RT from each side
        self.assertEqual(self.hold(two=["RB"]), [{"RT"}, set()])

    def test_other_right_side_buttons_do_nothing(self):
        self.group.set_game(self.game, 0)
        self.assertEqual(self.hold(two=["A", "START", "BACK"]), [set(), set()])
        self.hold(now=2)
        self.group.flush(10)
        self.assertEqual(self.outputs[1].sent[-1:], [set()])
        self.assertFalse(any(self.outputs[0].sent))

    def test_held_buttons_are_ignored_when_the_game_starts_and_closes(self):
        self.hold(two=["LB", "A"])
        self.group.set_game(self.game, 1)
        self.assertEqual(self.hold(two=["LB", "A"]), [set(), set()])
        self.hold()
        self.hold(two=["UP", "A"])
        self.group.set_game(None, 2)
        self.assertEqual(self.hold(two=["UP", "A"]), [set(), set()])
        self.hold()
        self.assertEqual(self.hold(two=["UP", "A"]), [set(), {"UP", "A"}])

    def test_left_side_is_main_after_a_swap_which_comes_back(self):
        self.group.swap_pads(0)
        self.group.set_game(self.game, 0)
        self.assertEqual(self.hold(one=["A"], two=["LB"]), [{"A", "LT"}, set()])
        self.hold()
        self.group.set_game(None, 1)
        self.assertEqual(self.hold(one=["A"]), [set(), {"A"}])

    def test_swapping_is_off(self):
        self.group.set_game(self.game, 0)
        for t in (0, 5):
            self.hold(one=["START"], two=["START"], now=t)
        self.assertEqual([p.pad for p in self.group.players][0], 1)
        self.assertEqual(self.outputs[0].sent[-1], {"START"})

    def test_losing_the_board_releases(self):
        self.group.set_game(self.game, 0)
        self.hold(one=["A"], two=["LB"])
        self.group.reset()
        self.assertEqual(self.outputs[0].sent[-1], set())

    def test_bad_solo_sections_are_rejected(self):
        game = '[player2]\nA = 23\n[[game]]\nname = "G"\nprocess = "G.exe"\n'
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.toml"
            for text in ("[game.solo]\n", '[game.solo]\nA = "FIRE"', '[game.solo]\nB = "A"',
                         '[[game.solo]]\nA = "B"'):
                path.write_text(game + text)
                with self.assertRaises(ValueError, msg=text):
                    controller.load_config(path)


START1, START2, A1 = 1, 2, 4  # bits of the Mega's state in the swap tests


def make_swap(players=(1, 2)):
    one, two = FakeOutput(), FakeOutput()
    swaps = []
    group = controller.Players(
        [PlayerConfig({"START": START1, "A": A1}), PlayerConfig({"START": START2})],
        [one, two], controller.SwapConfig("START", 3), swaps.append)
    if players != (1, 2):
        rule = controller.HoldRule("A", 2, 1.0, set(players))
        group.set_game(controller.Game("G", ["g.exe"], [rule]), 0)
    one.sent.clear()
    two.sent.clear()
    return group, one, two, swaps


class SwapTest(unittest.TestCase):
    def test_holding_both_starts_swaps_once(self):
        group, one, two, swaps = make_swap()
        both = START1 | START2
        for t in (0.0, 1.0, 2.9):
            group.update(both, t)
        self.assertEqual(swaps, [])
        group.update(both, 3.0)
        self.assertEqual(len(swaps), 1)
        self.assertEqual([p.pad for p in group.players], [2, 1])
        for t in (4.0, 7.0, 10.0):     # still held: no second swap
            group.update(both, t)
        self.assertEqual(len(swaps), 1)
        # The held STARTs were released on both pads and stay ignored.
        self.assertEqual((one.sent[-1], two.sent[-1]), (set(), set()))
        group.update(0, 11.0)
        group.update(A1, 12.0)         # player 1 now drives pad two
        self.assertEqual((one.sent[-1], two.sent[-1]), (set(), {"A"}))

    def test_swap_back_after_releasing(self):
        group, one, two, swaps = make_swap()
        for state, t in ((START1 | START2, 0), (START1 | START2, 3), (0, 4),
                         (START1 | START2, 5), (START1 | START2, 8)):
            group.update(state, t)
        self.assertEqual(len(swaps), 2)
        self.assertEqual([p.pad for p in group.players], [1, 2])

    def test_one_start_or_a_short_hold_does_not_swap(self):
        group, one, two, swaps = make_swap()
        for state, t in ((START1, 0), (START1, 5), (START1 | START2, 6),
                         (START2, 8), (START1 | START2, 8.5), (START1 | START2, 11)):
            group.update(state, t)
        self.assertEqual(swaps, [])
        self.assertEqual(one.sent[-1], {"START"})  # START still works normally

    def test_losing_the_board_cancels_the_hold(self):
        group, _, _, swaps = make_swap()
        group.update(START1 | START2, 0)
        group.reset()
        group.update(START1 | START2, 3)
        self.assertEqual(swaps, [])

    def test_player_macros_follow_the_pad(self):
        group, one, two, swaps = make_swap(players=(1,))
        for state, t in ((START1 | START2, 0), (START1 | START2, 3), (0, 4)):
            group.update(state, t)
        for t in (5.0, 5.2):            # two quick presses of A, now on pad two
            group.update(A1, t)
            group.update(0, t + 0.1)
        self.assertEqual(two.sent[-1], set())  # the pad 1 rule does not apply

    def test_config(self):
        swap = controller.load_config(Path(controller.__file__).with_name("arcade.toml")).swap
        self.assertEqual((swap.button, swap.seconds, swap.sound.name), ("START", 3, "swap.wav"))
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "swap.wav").write_bytes(b"")
            pins = "[player1]\nSTART = 22\n[player2]\nSTART = 23\n"
            def load(text):
                Path(folder, "a.toml").write_text(pins + text)
                return controller.load_config(Path(folder, "a.toml")).swap
            self.assertIsNone(load(""))
            self.assertEqual(load('[swap]\nsound = "swap.wav"').sound, Path(folder, "swap.wav"))
            self.assertEqual(load("[swap]\nsound = false\nseconds = 1.5").seconds, 1.5)
            for bad in ('[swap]\nbutton = "A"', "[swap]\nseconds = 0", '[swap]\nsound = "no.wav"',
                        "[swap]\nsound = 1", "[swap]\nspeed = 1"):
                with self.assertRaises(ValueError, msg=bad):
                    load(bad)


class GameDetectorTest(unittest.TestCase):
    def test_real_running_programs(self):
        running = controller.running_programs()
        self.assertIn("python.exe", running)
        game = controller.Game("Me", ["Python.exe".lower()], [])
        self.assertIs(controller.find_game([game], running), game)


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

    def right_joystick(self, x, y):
        self.right_stick = (x, y)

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

    def test_right_stick(self):
        output = controller.GamepadOutput(FakeVgamepad)
        output.send({"RS_UP", "RS_LEFT"})
        full = controller.STICK_MAX
        self.assertEqual((output.pad.stick, output.pad.right_stick), ((0, 0), (-full, full)))

    def test_shifted_directions_move_the_stick(self):
        configs = controller.load_config(Path(controller.__file__).with_name("arcade.toml")).players
        pad = FakeOutput()
        player = controller.Player(configs[0], pad, 1)
        up, back = configs[0].masks["UP"], configs[0].masks["BACK"]
        for state, now in ((up, 0), (0, 1), (back, 2), (back | up, 3), (back, 4), (0, 5)):
            player.update(state, now)
        player.flush(10)
        self.assertEqual(pad.sent, [{"UP"}, set(), {"LS_UP"}, set()])


if __name__ == "__main__":
    unittest.main()
