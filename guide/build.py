"""Builds the printable A4 user guide from arcade.toml.

    python guide/build.py        writes guide/out/guide.html and guide.pdf
"""
import base64
import json
import os
import subprocess
import sys
import tempfile
import tomllib
from html import escape
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

GUIDE = Path(__file__).resolve().parent
ROOT = GUIDE.parent
sys.path.insert(0, str(ROOT))
from controller import load_config  # noqa: E402

ASSETS, CACHE, OUT = GUIDE / "assets", GUIDE / "cache", GUIDE / "out"

# Where each button sits on the cabinet, by Mega pin. The stick is on the left.
PANELS = (
    {"rows": ((36, 38, 40), (30, 32, 34)), "start": 42, "back": 44, "colour": "#c8202c"},
    {"rows": ((37, 39, 41), (31, 33, 35)), "start": 43, "back": 45, "colour": "#1d5fbf"},
)
DIRECTIONS = ("UP", "DOWN", "LEFT", "RIGHT")


def data_uri(path):
    kind = "svg+xml" if path.suffix == ".svg" else path.suffix[1:]
    return f"data:image/{kind};base64,{base64.b64encode(path.read_bytes()).decode()}"


def icon(name, cls="icon"):
    if name.startswith(("LS_", "RS_")):  # the stick icon, then the direction
        return f"{icon(name[0] + 'STICK', cls)} {icon('ARROW_' + name[3:], cls)}"
    path = ASSETS / "buttons" / f"{name}.svg"
    if not path.is_file():
        return f"<b>{escape(name)}</b>"
    return f'<img class="{cls}" src="{data_uri(path)}" alt="{name}">'


def button_at(player, pin):
    for button, mask in player.masks.items():
        if mask == 1 << (pin - 22):
            return button
    return None


def inputs_for(name, player, remap):
    """The ways to make the gamepad send `name`, as (needs shift, button)."""
    plain = [(False, b) for b in player.masks
             if b != player.shift_key and remap.get(b, b) == name]
    if name == player.shift_key:
        plain.append((False, name))
    shifted = [(True, b) for b, v in player.shifted.items() if remap.get(v, v) == name]
    return plain or shifted


def press_html(name, player, remap):
    """What to do on the cabinet to make the gamepad send `name`."""
    ways = inputs_for(name, player, remap)
    if not ways:
        return icon(name)
    needs_shift, button = ways[0]
    what = icon(button)
    return f"{icon(player.shift_key)} + {what}" if needs_shift else what


def hold_text(rule, player, remap, labels):
    press = press_html(rule.press, player, remap)
    action = labels.get(rule.button)
    result = f"keep <b>{escape(action)}</b>" if action else f"keep {icon(rule.button)} held"
    if rule.taps > 1:
        start = f"Press {press} {rule.taps} times within {rule.seconds:g} s to {result}."
    else:
        start = f"Press {press} once to {result}."
    if rule.until == {rule.press}:
        stop = f"Press {press} again to stop."
    else:
        # A direction pressed with or without the shift key is one stick move.
        ways = dict.fromkeys(
            f"stick {icon(b)}" if b in DIRECTIONS else icon(b)
            for name in sorted(rule.until)
            for _, b in inputs_for(name, player, remap)[:1])
        stop = f"Press {' or '.join(ways)} to stop."
    if len(rule.players) == 1:
        stop += f" (Player {min(rule.players)} only.)"
    return f"{start} {stop}"


def solo_line(solo):
    """What the right side of the cabinet does in a single player game."""
    buttons, parts = dict(solo), []
    if all(buttons.get(d) == f"RS_{d}" for d in DIRECTIONS):
        for d in DIRECTIONS:
            del buttons[d]
        parts.append(f"stick = {icon('RSTICK')}")
    parts += [f"{icon(old)} = {icon(new)}" for old, new in buttons.items()]
    return f"One player, whole cabinet. Right side: {', '.join(parts)}"


def game_lines(game, player, labels):
    remap, lines = {}, []
    if game.solo:
        lines.append(solo_line(game.solo))
    if game.toggle:
        lines.append(f"{press_html(game.toggle, player, {})} switches between mode 1 "
                     "(at the start) and mode 2")
    for rule in game.remaps:
        notes = [f"player {min(rule.players)} only"] if len(rule.players) == 1 else []
        if rule.mode:
            notes.append(f"mode {rule.mode}")
        else:
            remap.update(rule.buttons)
        if not rule.guide:
            continue
        who = f" ({', '.join(notes)})" if notes else ""
        buttons = dict(rule.buttons)
        # The stick and D-pad trading places is one line, not eight.
        if all(buttons.get(d) == f"LS_{d}" and buttons.get(f"LS_{d}") == d for d in DIRECTIONS):
            for d in DIRECTIONS:
                del buttons[d], buttons[f"LS_{d}"]
            lines.append(f"The stick is now the {icon('LSTICK')}, and with "
                         f"{icon(player.shift_key)} the D-pad{who}")
        # So is the shifted stick moving to the right stick.
        if all(buttons.get(f"LS_{d}") == f"RS_{d}" for d in DIRECTIONS):
            for d in DIRECTIONS:
                del buttons[f"LS_{d}"]
            lines.append(f"{icon(player.shift_key)} + stick is now the {icon('RSTICK')}{who}")
        # A direction disabled with and without the shift key is one line.
        for d in DIRECTIONS:
            if buttons.get(d) == buttons.get(f"LS_{d}") == "NONE":
                del buttons[f"LS_{d}"]
        lines += [f"{icon(old)} does nothing{who}" if new == "NONE" else
                  f"{icon(old)} now sends {icon(new)}{who}" for old, new in buttons.items()]
    return lines + [hold_text(r, player, remap, labels) for r in game.holds if r.guide]


def fetch(url):
    request = Request(url, headers={"User-Agent": "arcade-guide-builder/1.0"})
    with urlopen(request, timeout=20) as response:
        return response.read()


def steam_id(name):
    query = urlencode({"term": name, "cc": "us", "l": "en"})
    items = json.loads(fetch(f"https://store.steampowered.com/api/storesearch/?{query}"))["items"]
    exact = [i for i in items if i["name"].casefold() == name.casefold()]
    return (exact or items)[0]["id"] if items else None


def find_logo(name, extra):
    """The logo file for a game, or None to print its name instead."""
    if "logo" in extra:
        return GUIDE / extra["logo"]
    try:
        app = extra.get("steam") or steam_id(name)
        if app is None:
            print(f"{name}: not found on Steam")
            return None
        path = CACHE / f"{app}.png"
        if not path.is_file():
            image = fetch(f"https://cdn.cloudflare.steamstatic.com/steam/apps/{app}/logo.png")
            CACHE.mkdir(exist_ok=True)
            path.write_bytes(image)
        return path
    except (OSError, ValueError, KeyError) as error:
        print(f"{name}: no logo ({error})")
        return None


def panel_html(number, player, layout):
    colour = layout["colour"]

    def button(pin, cls=""):
        name = button_at(player, pin)
        if name is None:
            return '<div class="slot"></div>'
        face = f'<div class="cap" style="background:{colour}"><span>{icon(name)}</span></div>'
        under = "<small>shift</small>" if name == player.shift_key else ""
        shifted = player.shifted.get(name)
        if shifted:
            under += f'<small>with {icon(player.shift_key)}: {icon(shifted)}</small>'
        return f'<div class="slot {cls}">{face}<div>{under}</div></div>'

    rows = "".join(f'<div class="row">{"".join(button(p) for p in row)}</div>'
                   for row in layout["rows"])
    return f'''<section class="panel" style="border-color:{colour}">
<h2 style="color:{colour}">Player {number}</h2>
<div class="deck">
 <div class="stick"><div class="ball" style="background:{colour}"></div>
  <div>D-pad {"".join(icon(d) for d in DIRECTIONS)}</div>
  <small>with {icon(player.shift_key)}: {icon("LSTICK")}</small></div>
 <div><div class="buttons">{rows}</div>
  <div class="row menu">{button(layout["start"])}{button(layout["back"])}</div></div>
</div></section>'''


def shift_html(player):
    key = player.shift_key
    if not key:
        return ""
    combos = "".join(
        f"<li>{icon(key)} + {icon(b)} = {icon(v)}</li>"
        for b, v in player.shifted.items())
    return f'''<h2 class="section">Shift key: {icon(key)}</h2>
<p>Hold {key} and press another button. {key} on its own is sent when you release it.</p>
<ul class="combos">{combos}</ul>'''


def page_html(config, extras):
    one = config.players[0]
    panels = "".join(panel_html(n, p, layout)
                     for n, (p, layout) in enumerate(zip(config.players, PANELS), 1))
    swap = ""
    if config.swap:
        swap = (f"<h2 class='section'>Swap sides</h2><p>Hold {icon(config.swap.button)} on both sides for "
                f"{config.swap.seconds:g} seconds. Do it again to swap back.</p>")
    cards = ""
    for game in config.games:
        extra = extras.get(game.name, {})
        items = game_lines(game, one, extra.get("labels", {}))
        if not items:  # nothing the player needs to know
            continue
        logo = find_logo(game.name, extra)
        title = (f'<img src="{data_uri(logo)}" alt="{escape(game.name)}">' if logo
                 else f"<span>{escape(game.name)}</span>")
        lines = "".join(f"<li>{line}</li>" for line in items)
        back = escape(extra.get("background", "#ffffff"))
        cards += f'<article><header style="background:{back}">{title}</header><ul>{lines}</ul></article>'
    style = (GUIDE / "style.css").read_text(encoding="utf-8")
    return f'''<!DOCTYPE html>
<html lang="en"><meta charset="utf-8"><title>Arcade user guide</title><style>{style}</style>
<div class="page"><img class="marquee" src="{data_uri(ASSETS / "xplate_b24c_marquee.png")}" alt="Arcacade">{panels}{shift_html(one)}{swap}</div>
<div class="page">{cards}</div></html>'''


def find_edge():
    for variable in ("ProgramFiles(x86)", "ProgramFiles"):
        path = Path(os.environ.get(variable, "")) / "Microsoft/Edge/Application/msedge.exe"
        if path.is_file():
            return path
    return None


def write_pdf(html, pdf):
    edge = find_edge()
    if edge is None:
        print(f"Edge not found: open {html} and print it from your browser.")
        return
    pdf.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        subprocess.run([edge, "--headless", "--disable-gpu", f"--user-data-dir={profile}",
                        "--no-pdf-header-footer", f"--print-to-pdf={pdf}", html.as_uri()],
                       check=True, capture_output=True, timeout=120)
    if not pdf.is_file():
        sys.exit("Edge did not write the PDF.")
    print(f"Wrote {pdf}")


def main():
    config = load_config(ROOT / "arcade.toml")
    with open(GUIDE / "games.toml", "rb") as file:
        extras = tomllib.load(file)
    OUT.mkdir(exist_ok=True)
    html = OUT / "guide.html"
    html.write_text(page_html(config, extras), encoding="utf-8")
    write_pdf(html, OUT / "guide.pdf")


if __name__ == "__main__":
    main()
