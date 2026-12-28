#!/usr/bin/env python3
"""Files finished downloads where Jellyfin expects shows and movies.

    downloads/the.show.s01e02.1080p.mkv -> shows/The Show/Season 01/The Show S01E02.mkv
    downloads/the.movie.2024.1080p.mkv  -> movies/The Movie (2024)/The Movie (2024).mkv

The files are hard linked, so the downloads stay where Transmission seeds them
from and take no extra space. Other names are left alone.

Transmission runs this for each finished torrent. Run by hand, it goes through
all the downloads.
"""

import os
import re
import shutil
from pathlib import Path

VIDEO = {".mkv", ".mp4", ".avi", ".m4v", ".mov", ".ts", ".wmv", ".webm"}
SUBTITLES = {".srt", ".ass", ".ssa", ".sub", ".idx", ".vtt"}
SMALL_WORDS = {"a", "an", "and", "at", "for", "from", "in", "of", "on", "or", "the", "to", "with"}

# Matches s01e02, S01.E02, s01 e02 and s01e02e03.
EPISODE = re.compile(r"(?<![a-z0-9])s(\d{1,2})[ ._-]?e(\d{1,3})(?:-?e(\d{1,3}))?(?![0-9])", re.I)
# The last year in the name: "Blade.Runner.2049.2017" is from 2017.
MOVIE = re.compile(r"^(.+)[ ._(\[]+((?:19|20)\d\d)(?=[ ._)\]-]|$)")
# A site name or group in front of the title.
PREFIX = re.compile(r"^(\[[^\]]*\]|www\.\S+)[ ._-]*", re.I)
# The language of a subtitle file, such as ".en" or ".en.forced".
LANGUAGE = re.compile(r"(\.[a-z]{2,3})?(\.(forced|sdh))?$", re.I)


def clean_title(text):
    words = re.sub(r"[._]+", " ", PREFIX.sub("", text)).strip(" -([").split()
    shouting = len(words) > 1 and text.isupper()
    titled = []
    for i, word in enumerate(words):
        if word.islower() or shouting:
            word = word.lower()
            if i == 0 or word not in SMALL_WORDS:
                word = word[:1].upper() + word[1:]
        titled.append(word)
    return " ".join(titled)


def destination(name):
    """Where a file of this name goes, relative to the media folder, or None."""
    stem, suffix = os.path.splitext(name)
    suffix = suffix.lower()
    if suffix not in VIDEO | SUBTITLES or re.search(r"(?<![a-z])sample(?![a-z])", stem, re.I):
        return None
    language = ""
    if suffix in SUBTITLES:
        language = LANGUAGE.search(stem).group()
        stem = stem[:len(stem) - len(language)]

    episode = EPISODE.search(stem)
    if episode:
        title = clean_title(stem[:episode.start()])
        # "Show 2024" is how to tell it from an older show: Jellyfin wants "Show (2024)".
        title = re.sub(r"(?<=.) \(?((?:19|20)\d\d)\)?$", r" (\1)", title)
        if not title:
            return None
        season, first, last = episode.groups()
        number = f"S{int(season):02}E{int(first):02}" + (f"-E{int(last):02}" if last else "")
        return Path("shows", title, f"Season {int(season):02}", f"{title} {number}{language}{suffix}")

    movie = MOVIE.match(stem)
    if movie:
        title = clean_title(movie[1])
        if title:
            title = f"{title} ({movie[2]})"
            return Path("movies", title, f"{title}{language}{suffix}")
    return None


def link(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(source, target)
    except OSError:
        # The folder does not allow hard links: copy instead. Copy under another
        # name first, so that a failed copy does not pass for the file.
        part = target.with_name(target.name + ".part")
        try:
            shutil.copyfile(source, part)
            os.replace(part, target)
        finally:
            part.unlink(missing_ok=True)


def organize(path, media):
    """Files path, or every file under it. Returns a line about each video or
    subtitle file that was not already filed."""
    files = sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else [path]
    report = []
    for source in files:
        if source.suffix.lower() not in VIDEO | SUBTITLES:
            continue
        relative = destination(source.name)
        if relative is None:
            report.append(f"left alone, name not recognized: {source.name}")
            continue
        target = media / relative
        if target.exists():
            if not os.path.samefile(source, target) and target.stat().st_size != source.stat().st_size:
                report.append(f"left alone, {relative} already exists: {source.name}")
            continue
        try:
            link(source, target)
            report.append(f"{source.name} -> {relative}")
        except OSError as error:
            report.append(f"failed: {source.name}: {error}")
    return report


def main():
    media = Path(os.environ.get("MEDIA_DIR", "/media"))
    # Transmission sets these for the torrent that has just finished.
    folder, name = os.environ.get("TR_TORRENT_DIR"), os.environ.get("TR_TORRENT_NAME")
    path = Path(folder, name) if folder and name else media / "downloads"
    report = organize(path, media)
    for line in report:
        print(line)
    log = os.environ.get("ORGANIZE_LOG", "/config/organize.log")
    if report and os.path.isdir(os.path.dirname(log)):
        with open(log, "a", encoding="utf-8") as file:
            file.writelines(line + "\n" for line in report)


if __name__ == "__main__":
    main()
