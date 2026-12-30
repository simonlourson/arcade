# Arcade controller

Turns an Arduino Mega 2560 and 24 arcade buttons into two Xbox 360 controllers
on Windows.

    buttons -> Mega -> USB serial -> controller.py -> ViGEmBus -> games

## Set up a PC

You need 64-bit Windows 10 or 11 and Python 3.12 (3.11 is the minimum). In
PowerShell, from this folder:

    py -3.12 -m venv .venv
    .venv\Scripts\python.exe -m pip install -r requirements.txt

The second command also opens the ViGEmBus driver installer if the driver is
missing. Accept it and the admin prompt. The window may open behind others.

## Run

    .venv\Scripts\python.exe controller.py

Keep it running while you play: the controllers only exist while it is open.
The Mega is found automatically. Ctrl+C stops it.

To check the wiring, show button presses as text instead. This creates no
controllers and does not need the driver:

    .venv\Scripts\python.exe controller.py --print

## Wiring

Connect each button between its pin and GND. No resistors are needed.

| Button | Player 1 | Player 2 |
|--------|----------|----------|
| UP     | 22       | 23       |
| DOWN   | 24       | 25       |
| LEFT   | 26       | 27       |
| RIGHT  | 28       | 29       |
| A      | 30       | 31       |
| B      | 36       | 37       |
| X      | 32       | 33       |
| Y      | 34       | 35       |
| LB     | 38       | 39       |
| RB     | 40       | 41       |
| START  | 44       | 45       |
| BACK   | 42       | 43       |

**The two pins next to 22 and 23 are 5V: never connect a button to them.** GND is
at the other end of the same connector, next to 52 and 53.

To change the layout, edit `arcade.toml` and restart `controller.py`. The Mega
does not need to be reprogrammed as long as you stay on pins 22 to 45.

## Shift key

Like on an I-PAC, BACK works as a shift key: hold it and press RB to send RT,
or LB to send LT. X sends a left stick click (LS) and Y a right stick click
(RS). START sends the Xbox guide button. The directions move the left analog stick instead of the
D-pad while BACK is held. BACK alone is sent when you release it, as a short tap,
unless it shifted another button in the meantime. Buttons without a shifted
value work normally while BACK is held.

The shift key and the shifted buttons are set in the `[player1.shift]` and
`[player2.shift]` sections of `arcade.toml`. Remove a section to make BACK a
normal button again.

## Swapping sides

Hold START on both sides for 3 seconds to swap the controllers: each side then
drives the other side's gamepad, and a voice announces it. Do it again to swap back.
Restarting `controller.py` also undoes it. The game sees START during those
3 seconds, so it may pause.

The button, the time and the sound are set in the `[swap]` section of
`arcade.toml`.

## Game macros

`controller.py` checks which programs are running and can change the controls
for specific games. One kind of macro: pressing a button
several times quickly keeps it held, until you press it again. In Cuphead,
pressing fire (Y) 5 times within 1.5 seconds keeps it firing. Raptor: Call of
the Shadows does the same with A.

A game can also remap or disable buttons. In Kingdom Two Crowns, LB sends LT and RB sends
LB. BACK + left, pressed once, keeps LEFT held until you press right (with or
without BACK), and the same the other way round.
In Overcooked, the stick moves the analog stick, and BACK + stick is the D-pad.

A game can have two modes, shared by both players. It starts in mode 1, and a
voice says when the mode changes. In Kingdom Two Crowns, BACK + down on either
side switches between mode 1, for the menus, and mode 2, where down does nothing.

Blasphemous and Dead Cells are single player, so one player gets the whole
cabinet: the right side's stick is the right analog stick, and its LB and RB are
LT and RT. Its other buttons do nothing, and swapping sides is off.

Games and macros are set in `[[game]]` sections at the end of `arcade.toml`,
where comments explain the settings. Restart `controller.py` after a change.

## Files

- `controller.py`: reads the Mega and drives the virtual controllers
- `arcade.toml`: which pin is which button
- `sounds/`: the spoken announcements
- `arcade_controller/`: the sketch that runs on the Mega
- `button_test/` and `listen.ps1`: wiring test for any pin. It replaces the
  sketch on the Mega, so upload `arcade_controller` again afterwards.
- `test_controller.py`: run with `.venv\Scripts\python.exe -m unittest`

The sketches can be uploaded with the Arduino IDE, with the board set to
"Arduino Mega or Mega 2560".

## Printable user guide

    .venv\Scripts\python.exe guide\build.py

writes `guide\out\guide.pdf`: two A4 pages with the cabinet layout and the game
macros, read from `arcade.toml`. Print it in colour at 100% scale. Run it again
after changing a control. `guide = false` on a remap or hold in `arcade.toml`
leaves it out. It needs Edge, and internet access the first time to
download the game logos from Steam. Extra details per game (what a button does,
Steam ID, logo) are in `guide/games.toml`, the artwork sources in
`guide/assets/SOURCES.md`, and the cabinet's button positions at the top of
`guide/build.py`.
