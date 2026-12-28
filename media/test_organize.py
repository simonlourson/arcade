import os
import tempfile
import unittest
from pathlib import Path

import organize


class DestinationTest(unittest.TestCase):
    def check(self, name, expected):
        result = organize.destination(name)
        self.assertEqual(result and result.as_posix(), expected, name)

    def test_episode(self):
        title = "Harry Potter and the Philosophers Stone"
        self.check("harry.potter.and.the.philosophers.stone.s01e02.1080p.web.h264-cakes[EZTVx.to].mkv",
                   f"shows/{title}/Season 01/{title} S01E02.mkv")

    def test_episode_variants(self):
        self.check("series.s01.e01.mkv", "shows/Series/Season 01/Series S01E01.mkv")
        self.check("The_Show_S2E3E4.mp4", "shows/The Show/Season 02/The Show S02E03-E04.mp4")
        self.check("[group] the show 2024 - s01e01.mkv",
                   "shows/The Show (2024)/Season 01/The Show (2024) S01E01.mkv")

    def test_movie(self):
        self.check("blade.runner.2049.2017.1080p.mkv",
                   "movies/Blade Runner 2049 (2017)/Blade Runner 2049 (2017).mkv")
        self.check("The Movie (2024).mp4", "movies/The Movie (2024)/The Movie (2024).mp4")

    def test_subtitles_keep_their_language(self):
        self.check("show.s01e01.720p.srt", "shows/Show/Season 01/Show S01E01.srt")
        self.check("show.s01e01.en.srt", "shows/Show/Season 01/Show S01E01.en.srt")

    def test_left_alone(self):
        for name in ("holiday.mkv", "s01e01.mkv", "show.s01e01.nfo", "show.s01e01.sample.mkv"):
            self.check(name, None)


class OrganizeTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.media = Path(folder.name)
        self.source = self.media / "downloads" / "pack" / "show.s01e01.mkv"
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes(b"video")
        self.target = self.media / "shows" / "Show" / "Season 01" / "Show S01E01.mkv"

    def test_links_and_keeps_the_download(self):
        self.assertEqual(len(organize.organize(self.media / "downloads", self.media)), 1)
        self.assertTrue(os.path.samefile(self.source, self.target))
        self.assertEqual(organize.organize(self.media / "downloads", self.media), [])

    def test_does_not_overwrite(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b"another version")
        report = organize.organize(self.source, self.media)
        self.assertIn("already exists", report[0])
        self.assertEqual(self.target.read_bytes(), b"another version")


if __name__ == "__main__":
    unittest.main()
