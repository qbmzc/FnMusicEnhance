import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2] / "app" / "server"
sys.path.insert(0, str(ROOT))

import match
from search import aggregate, verify
from search.platforms import kugou

SONG = {"guid": "g", "title": "晴天", "artist": "周杰伦", "album": "叶惠美",
        "duration": 269000}


def cand(title="晴天", artist="周杰伦", album="叶惠美", duration=269000, **extra):
    return dict({"id": "1", "title": title, "artist": artist, "album": album,
                 "duration": duration, "date": "", "trackNumber": "",
                 "discNumber": "", "picUrl": ""}, **extra)


class VerifyTests(unittest.TestCase):
    def check(self, accepted, song, candidate):
        score, reason = verify.evaluate(song, candidate)
        self.assertEqual(bool(score), accepted, (song, candidate, score, reason))

    def test_accepts_same_recording(self):
        for candidate in (
            cand(), cand(duration=271000), cand(duration=0),
            cand(title="晴天 (电视剧主题曲)"), cand(title="《晴天》"),
            cand(artist="周杰倫"), cand(artist="周杰伦 (Jay Chou)"),
            cand(artist="周杰伦/杨瑞代"), cand(album="精选"),
        ):
            self.check(True, SONG, candidate)
        self.check(True, dict(SONG, artist="Jay Chou"), cand())
        self.check(True, dict(SONG, artist=""), cand())
        self.check(True, dict(SONG, title="Hello (feat. B)", artist="A"),
                   cand(title="Hello", artist="A/B"))

    def test_rejects_different_recording(self):
        for candidate in (
            cand(title="雨天"), cand(title="晴天2"), cand(artist="某翻唱"),
            cand(title="晴天 (Live)"), cand(title="晴天 - Live"),
            cand(title="晴天(live版)"), cand(title="晴天 (DJ阿卓版)"),
            cand(title="晴天 (伴奏)"), cand(title="晴天 (Remix)"),
            cand(title="晴天 (女声版)"), cand(duration=180000, album="热歌"),
            cand(album="2004 无与伦比 演唱会 Live"),
        ):
            self.check(False, SONG, candidate)

    def test_real_platform_results(self):
        song = {"title": "晴天", "artist": "周杰伦", "duration": 269000}
        self.check(False, song, cand(title="晴天 (原唱 周杰伦)", artist="RyaVocal",
                                     album="", duration=270000))
        self.check(False, song, cand(artist="RyaVocal", album=""))
        self.check(True, {"title": "海闊天空", "artist": "BEYOND"},
                   cand(title="海阔天空-《九五2班》网络电影插曲", artist="Beyond"))
        self.check(True, {"title": "孤勇者", "artist": "陈奕迅", "duration": 256000},
                   cand(title="孤勇者-《英雄联盟：双城之战》动画剧集中文主题曲",
                        artist="陈奕迅", duration=256000))

    def test_version_markers_must_match_both_ways(self):
        live = dict(SONG, title="晴天 (Live)")
        self.check(True, live, cand(title="晴天 - Live"))
        self.check(False, live, cand())
        self.check(False, dict(SONG, title="组曲 (上)"), cand(title="组曲 (下)"))
        self.check(True, dict(SONG, album="演唱会 Live"),
                   cand(title="晴天 (Live)", album="演唱会 Live"))
        self.check(True, dict(SONG, title="Live Forever"), cand(title="Live Forever"))

    def test_unknown_artist_requires_duration(self):
        unknown = dict(SONG, artist="未知歌手")
        self.check(False, unknown, cand(duration=0))
        self.check(False, unknown, cand(duration=277000))
        self.check(False, dict(unknown, duration=0), cand())

    def test_filename_references_accept_either_order(self):
        for name in ("周杰伦 - 晴天", "晴天 - 周杰伦", "晴天-周杰伦", "晴天"):
            refs = verify.references_from_filename(name, SONG)
            self.assertTrue(verify.best_score(refs, cand())[0], name)
            self.assertFalse(verify.best_score(refs, cand(title="雨天"))[0], name)


class MatchOneTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        ts = "created_at, updated_at"
        self.conn.executescript(f"""
            CREATE TABLE track(id, guid, title, album_id, cover_guid, year, disc_no,
              track_no, duration_ms, audio_file_id, metadata_mode, {ts});
            CREATE TABLE audio_file(id, path);
            CREATE TABLE artist(id, guid, name, name_latin_full, metadata_mode, {ts});
            CREATE TABLE album(id, guid, name, name_latin_full, metadata_mode, {ts});
            CREATE TABLE album_artist(id, album_id, artist_id, artist_order, {ts});
            CREATE TABLE track_artist(id, track_id, artist_id, artist_order, {ts});
            CREATE TABLE lyric(id, guid, track_id, source, stored_guid, {ts});
            INSERT INTO track(id, guid, title, duration_ms, audio_file_id)
              VALUES (1, 'g', '晴天', 269000, 1);
            INSERT INTO audio_file VALUES (1, '/music/01. 周杰伦 - 晴天.flac');
            INSERT INTO artist(id, guid, name) VALUES (1, 'a1', '周杰伦'), (2, 'a2', '林俊杰');
            INSERT INTO track_artist(id, track_id, artist_id, artist_order) VALUES (1, 1, 1, 0);
        """)
        self.results = {}
        self.keywords = []
        self.lyric_calls = []

        def search(keyword, sources, **_kwargs):
            sid = sources[0]
            self.keywords.append((sid, keyword))
            items = self.results.get(sid, [])
            if callable(items):
                items = items(keyword)
            return ([{"pluginId": sid, "items": items}] if items else []), len(items)

        def lyrics(platform, song, **kwargs):
            self.lyric_calls.append((platform, song["songId"], kwargs["search_fallback"]))
            text = self.lyrics.get(platform)
            return {"original": [[0, 1, text]] if text else []}

        self.lyrics = {"qq": "新歌词"}
        for target, name, value in (
            (match.aggregate, "search_songs", search),
            (match.aggregate, "get_lyrics", lyrics),
            (match, "_download_image", lambda url: b"x" * 64),
            (match, "_write_cover_file", lambda *a: None),
            (match, "_remove_cover_file", lambda *a: None),
            (match, "LYRIC_ROOT", self.temp.name),
        ):
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def run_match(self, wants, mode="fill", sources=("qq",), filename=False, **song):
        return match._match_one(self.conn, dict(SONG, **song), list(sources), None,
                                set(wants), mode, filename)

    def scalar(self, sql):
        row = self.conn.execute(sql).fetchone()
        return row[0] if row else None

    def track_artist(self):
        return self.scalar("SELECT a.name FROM track_artist t JOIN artist a ON a.id = t.artist_id")

    def seed_lyric(self):
        guid = "0" * 32
        path = Path(self.temp.name) / "00" / guid
        path.parent.mkdir()
        path.write_text("原歌词", encoding="utf-8")
        self.conn.execute("INSERT INTO lyric(id, guid, track_id, stored_guid) "
                          "VALUES (1, 'l', 1, ?)", (guid,))
        return path

    def test_skips_wrong_first_candidate(self):
        self.results["qq"] = [cand(title="晴天 (DJ版)", artist="某翻唱", id="bad"), cand()]
        r = self.run_match(["title", "album"])
        self.assertEqual((r["matched"], r["matchedArtist"]), (True, "周杰伦"))

    def test_completeness_does_not_beat_correctness(self):
        self.results["qq"] = [cand(), cand(title="雨天", artist="别人", trackNumber="1")]
        r = self.run_match(["title", "album", "trackNumber"], mode="overwrite")
        self.assertEqual(r["matchedTitle"], "晴天")
        self.assertIsNone(self.scalar("SELECT track_no FROM track"))

    def test_no_credible_candidate_writes_nothing(self):
        self.results["qq"] = [cand(title="雨天", artist="路人", album="新专辑", picUrl="u")]
        before = list(self.conn.iterdump())
        r = self.run_match(["title", "artist", "album", "cover", "lyrics"], "overwrite")
        self.assertFalse(r["matched"])
        self.assertIn("标题不一致", r["error"])
        self.assertEqual(before, list(self.conn.iterdump()))

    def test_fill_keeps_existing_artist_lyrics_and_cover(self):
        path = self.seed_lyric()
        self.conn.execute("UPDATE track SET cover_guid = 'old'")
        self.results["qq"] = [cand(artist="周杰伦/杨瑞代", picUrl="u")]
        r = self.run_match(["artist", "lyrics", "cover"])
        self.assertTrue(r["matched"])
        self.assertFalse(r["lyricsUpdated"] or r["coverUpdated"])
        self.assertEqual(path.read_text(encoding="utf-8"), "原歌词")
        self.assertEqual(self.scalar("SELECT cover_guid FROM track"), "old")
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM track_artist"), 1)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM artist"), 2)

    def test_fill_writes_missing_artist_lyrics_and_cover(self):
        self.conn.execute("DELETE FROM track_artist")
        self.results["qq"] = [cand(picUrl="u")]
        r = self.run_match(["artist", "lyrics", "cover"], artist="")
        self.assertTrue(r["lyricsUpdated"] and r["coverUpdated"])
        self.assertEqual(self.track_artist(), "周杰伦")

    def test_overwrite_replaces_existing_lyrics_and_cover(self):
        path = self.seed_lyric()
        self.conn.execute("UPDATE track SET cover_guid = 'old'")
        self.results["qq"] = [cand(picUrl="u")]
        r = self.run_match(["lyrics", "cover"], "overwrite")
        self.assertTrue(r["lyricsUpdated"] and r["coverUpdated"])
        self.assertFalse(path.exists())
        self.assertNotEqual(self.scalar("SELECT cover_guid FROM track"), "old")

    def test_database_duration_is_used_when_request_has_none(self):
        self.results["qq"] = [cand(duration=180000, album="热歌")]
        r = self.run_match(["title"], duration=0)
        self.assertIn("时长不一致", r["error"])

    def test_complement_requires_same_song_and_album(self):
        self.results = {
            "qq": [cand()],
            "kugou": [cand(album="精选", trackNumber="9")],
            "netease": [cand(trackNumber="3")],
        }
        self.run_match(["trackNumber"], sources=("qq", "kugou", "netease"))
        self.assertEqual(self.scalar("SELECT track_no FROM track"), 3)

    def test_lyrics_from_other_platform_use_its_own_verified_id(self):
        self.lyrics = {"netease": "网易歌词"}
        self.results = {"qq": [cand(id="qq-1")],
                        "netease": [cand(title="雨天", id="ne-bad"), cand(id="ne-1")]}
        r = self.run_match(["lyrics"], sources=("qq", "netease"))
        self.assertTrue(r["lyricsUpdated"])
        self.assertEqual(self.lyric_calls,
                         [("qq", "qq-1", False), ("netease", "ne-1", False)])

    def test_retries_with_simplified_keyword(self):
        self.results["qq"] = lambda kw: [cand()] if kw == "晴天 周杰伦" else []
        r = self.run_match(["title"], title="晴天 (电视剧主题曲) feat. 某人",
                           artist="周杰伦/某人")
        self.assertTrue(r["matched"])
        self.assertEqual(len(self.keywords), 2)

    def test_prefer_filename_ignores_bad_tags(self):
        self.results["qq"] = [cand(title="乱码", artist="x"), cand()]
        r = self.run_match(["title"], "overwrite", filename=True, title="乱码", artist="x")
        self.assertEqual(r["matchedTitle"], "晴天")

    def test_same_name_albums_are_separated_by_artist(self):
        self.conn.executescript("""
            INSERT INTO album(id, guid, name) VALUES (1, 'b1', '精选集');
            INSERT INTO album_artist(id, album_id, artist_id) VALUES (1, 1, 2);
        """)
        other = match._resolve_album(self.conn, "精选集", [1])
        self.assertNotEqual(other, 1)
        self.assertEqual(match._resolve_album(self.conn, "精选集", [1]), other)
        self.assertEqual(match._resolve_album(self.conn, "精选集", [2]), 1)

    def test_compilation_album_is_reused(self):
        self.conn.executescript("""
            INSERT INTO artist(id, guid, name) VALUES (3, 'a3', '群星');
            INSERT INTO album(id, guid, name) VALUES (1, 'b1', '合辑一');
            INSERT INTO album_artist(id, album_id, artist_id) VALUES (1, 1, 3);
        """)
        self.assertEqual(match._resolve_album(self.conn, "合辑一", [1]), 1)


class SourceTests(unittest.TestCase):
    def test_kugou_audio_id_is_not_a_track_number(self):
        mapper = next(v for k, v in vars(kugou).items()
                      if k.startswith("_map") and callable(v))
        self.assertEqual(mapper({"songname": "晴天", "album_audio_id": 123})["trackNumber"], "")

    def test_lyric_search_fallback_can_be_disabled(self):
        class Impl:
            @staticmethod
            def get_lyrics(song, timeout=8): return {}
            @staticmethod
            def search_songs(*args, **kwargs): raise AssertionError("不应重新搜索")
        registry = {"x": {"impl": Impl, "name": "x", "capabilities": ["getLyrics"]}}
        with patch.object(aggregate.source_registry, "SOURCE_REGISTRY", registry):
            data = aggregate.get_lyrics("x", {"title": "晴天"}, search_fallback=False)
        self.assertEqual(data["original"], [])


if __name__ == "__main__":
    unittest.main()
