"""proxy/local_files.py —— 本地曲目索引 / 标签 / 封面 单元测试。

背景：本地曲目 guid 是合成的 local:file:<sha1>。v2.9.5 之前 metadata 与封面都
转发给官方后端（它不认这个 guid），于是封面 400、元数据空、duration=0 被客户端
判定不可播——歌单有清单但就是放不了。这些用例把「自己从文件里读出来」钉死。
"""

from __future__ import annotations

import os

import pytest

try:  # 作为包导入（从仓库根跑 pytest）
    from proxy import app, local_files
except ImportError:  # 扁平导入（从 proxy/ 目录跑）
    import app  # type: ignore
    import local_files  # type: ignore


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    """把索引与封面缓存都指到 tmp，别污染仓库。"""
    monkeypatch.setenv("FNMUSIC_CACHE_DIR", str(tmp_path / "cache"))
    local_files.reset_for_test()
    yield
    local_files.reset_for_test()


def _mk(tmp_path, name: str, payload: bytes = b"F" * 512) -> str:
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return str(path)


# ---------------------------------------------------------------------------
# 索引：sha1 → path
# ---------------------------------------------------------------------------

def test_guid_is_stable_across_relative_and_absolute(tmp_path):
    p = _mk(tmp_path, "a.flac")
    assert local_files.sha1_of_path(p) == local_files.sha1_of_path(os.path.abspath(p))


def test_record_then_lookup_roundtrip(tmp_path):
    p = _mk(tmp_path, "歌手 - 歌曲.flac")
    local_files.record_files([{"path": p, "title": "歌曲", "artist": "歌手", "ext": "flac"}])
    guid = "local:file:" + local_files.sha1_of_path(p)
    ent = local_files.lookup(guid)
    assert ent and ent["path"] == p and ent["title"] == "歌曲"
    assert local_files.resolve(guid) == p


def test_lookup_returns_none_for_unknown_guid():
    assert local_files.lookup("local:file:deadbeef") is None
    assert local_files.resolve("local:file:deadbeef") is None


def test_lookup_returns_none_when_file_vanished(tmp_path):
    """文件被移走/删掉时不能返回陈旧路径，否则播放会去读一个不存在的文件。"""
    p = _mk(tmp_path, "gone.flac")
    local_files.record_files([{"path": p, "title": "x", "artist": "", "ext": "flac"}])
    guid = "local:file:" + local_files.sha1_of_path(p)
    os.unlink(p)
    assert local_files.lookup(guid) is None


def test_index_survives_new_process(tmp_path):
    """索引必须落盘：metadata/cover 请求发生在另一次构建之后。"""
    p = _mk(tmp_path, "子.dir", b"")
    p = _mk(tmp_path / "子", "歌手 - 歌.flac")
    local_files.record_files([{"path": p, "title": "歌", "artist": "歌手", "ext": "flac"}])
    local_files.reset_for_test()          # 模拟进程重启（内存缓存清空）
    guid = "local:file:" + local_files.sha1_of_path(p)
    assert local_files.resolve(guid) == p


# ---------------------------------------------------------------------------
# 标签探测
# ---------------------------------------------------------------------------

def test_probe_gives_real_size_and_zero_duration_for_junk(tmp_path):
    """文件不是音频/损坏时：体积要真、时长可以给 0，但绝不能抛异常。"""
    p = _mk(tmp_path, "junk.flac", b"X" * 1234)
    info = local_files.probe(p)
    assert info["size"] == 1234
    assert info["duration"] >= 0


def test_probe_missing_file_is_safe(tmp_path):
    info = local_files.probe(str(tmp_path / "nope.flac"))
    assert info["duration"] == 0 and info["size"] == 0


# ---------------------------------------------------------------------------
# 封面
# ---------------------------------------------------------------------------

def test_sibling_cover_is_found(tmp_path):
    folder = tmp_path / "album"
    song = _mk(folder, "歌手 - 歌.flac")
    (folder / "cover.jpg").write_bytes(b"\xff\xd8\xfffake-jpeg")
    local_files.record_files([{"path": song, "title": "歌", "artist": "歌手", "ext": "flac"}])
    guid = "local:file:" + local_files.sha1_of_path(song)
    found = local_files.cover(guid)
    assert found is not None
    data, mime = found
    assert data == b"\xff\xd8\xfffake-jpeg" and mime == "image/jpeg"


def test_cover_returns_none_for_artless_file_and_negative_caches(tmp_path):
    """无内嵌图也无同目录图 → None；且第二次直接命中负缓存，不再解标签。"""
    song = _mk(tmp_path, "artless.flac")
    local_files.record_files([{"path": song, "title": "t", "artist": "a", "ext": "flac"}])
    guid = "local:file:" + local_files.sha1_of_path(song)
    assert local_files.cover(guid) is None
    assert local_files.cover(guid) is None   # 再调一次不能炸，也不该重复解析


def test_cover_unknown_guid_is_none():
    assert local_files.cover("local:file:unknown") is None


# ---------------------------------------------------------------------------
# metadata 应答形状（客户端会无防护读这些字段）
# ---------------------------------------------------------------------------

def test_local_metadata_payload_shape(tmp_path):
    """genres / album / artists 缺一，客户端 resolveTrackPlayback 就抛错并跳过播放。"""
    song = _mk(tmp_path, "歌手 - 歌.flac")
    local_files.record_files([{"path": song, "title": "歌", "artist": "歌手", "ext": "flac"}])
    guid = "local:file:" + local_files.sha1_of_path(song)
    entry = local_files.entry_with_probe(guid)
    body = app.build_local_metadata_payload(guid, entry)

    assert body["code"] == 0
    track = body["data"]["track"]
    assert isinstance(track["genres"], list)
    assert isinstance(track["album"], dict)
    assert isinstance(track["artists"], list)
    assert track["guid"] == guid
    assert track["album"]["coverId"] == guid
    assert track["duration"] >= 0


def test_local_duration_uses_same_unit_as_online():
    """决定性回归：duration 单位必须与在线曲目一致（毫秒）。

    早期本地版填的是秒，客户端把 240 读成 240 毫秒 → 判定不可播，表现就是
    「列表有歌、点开没反应」。这里直接拿在线构造器做对照，不许再分叉。
    """
    online = app.build_online_track({
        "id": "netease:1", "source": "netease",
        "duration_s": 180.0, "file_size": 4096, "ext": "flac",
        "title": "t", "artist": "a", "album": "b",
    })
    local = app.build_local_metadata_payload("local:file:abc", {
        "path": "/x/t.flac", "duration": 180, "duration_ms": 180000,
        "size": 4096, "ext": "flac", "bitrate": 900000,
        "sample_rate": 44100, "channels": 2,
    })
    assert local["data"]["track"]["duration"] == online["duration"] == 180000
    assert local["data"]["track"]["duration_s"] == online["duration_s"] == 180.0


def test_local_audiospec_carries_path_with_extension():
    """audioSpec.path 必须带真实后缀：飞牛 ll() 靠它解析容器格式。"""
    body = app.build_local_metadata_payload("local:file:abc", {
        "path": "/x/t.flac", "duration": 180, "duration_ms": 180000,
        "size": 4096, "ext": "flac",
    })
    spec = body["data"]["track"]["audioSpec"]
    assert spec["path"].endswith(".flac"), spec
    assert spec["format"] == spec["codec"] == spec["container"] == "flac"
    assert spec["duration"] == 180000
    assert spec["size"] == 4096


def test_local_metadata_title_falls_back_to_filename(tmp_path):
    """标签里没标题时，用文件名兜底，不能返回空壳条目。"""
    song = _mk(tmp_path, "歌手 - 歌.flac")
    guid = "local:file:" + local_files.sha1_of_path(song)
    body = app.build_local_metadata_payload(guid, {"path": song, "ext": "flac"})
    track = body["data"]["track"]
    assert track["title"] == "歌手 - 歌"
    assert track["album"]["name"]
    assert isinstance(track["genres"], list)


def test_local_metadata_path_is_real_absolute_path(tmp_path):
    """客户端「文件位置」必须显示真实路径，不能是 local/<sha1>.mp3 这种假路径。

    v2.9.12 之前 audioSpec.path 写的是 local/<sha1>.<ext>，后缀是真的但路径是
    假的——用户点开歌曲详情看到的「文件位置」毫无意义。播放走 /track/stream
    按 guid 反查路径，本来就不依赖这个字段，改成真实路径没有任何风险。
    """
    song = _mk(tmp_path, "许嵩 - 庐州月.flac")
    guid = "local:file:" + local_files.sha1_of_path(song)
    body = app.build_local_metadata_payload(guid, {
        "path": song, "ext": "flac", "duration": 200,
        "duration_ms": 200000, "size": 1024,
    })
    track = body["data"]["track"]
    assert track["audioSpec"]["path"] == song, "必须是真实绝对路径"
    assert track["path"] == song
    assert track["filePath"] == song
    assert not track["audioSpec"]["path"].startswith("local/"), "不能再是假路径"
    assert track["audioSpec"]["path"].endswith(".flac"), "后缀仍要真实（ll() 靠它解析容器）"


def test_local_metadata_path_falls_back_when_index_has_no_path():
    """索引里没存路径时退回 local/<sha>.<ext>，绝不留空（空 path 拿不到容器格式）。"""
    body = app.build_local_metadata_payload("local:file:deadbeef", {"ext": "mp3"})
    assert body["data"]["track"]["audioSpec"]["path"] == "local/deadbeef.mp3"


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "gb18030"])
def test_local_lyrics_sidecar_encodings(tmp_path, encoding):
    path = _mk(tmp_path, "歌手 - 歌曲.flac")
    text = "[00:01.20]你好世界"
    from pathlib import Path
    Path(path).with_suffix(".lrc").write_bytes(text.encode(encoding))
    local_files.record_files([{"path": path}])
    guid = "local:file:" + local_files.sha1_of_path(path)
    assert local_files.lyrics(guid) == text


def test_local_lyrics_embedded_id3(tmp_path):
    from mutagen.id3 import ID3, USLT
    path = str(tmp_path / "song.mp3")
    tags = ID3()
    tags.add(USLT(encoding=3, lang="eng", desc="", text="[00:02.00]Embedded"))
    tags.save(path)
    # Mutagen identifies audio containers; this fixture has tags without MPEG frames.
    import mutagen
    from unittest.mock import patch
    from types import SimpleNamespace
    with patch.object(mutagen, "File", return_value=SimpleNamespace(tags=ID3(path))):
        assert local_files.lyrics_from_path(path) == "[00:02.00]Embedded"


def test_local_lyrics_embedded_flac_tags(tmp_path, monkeypatch):
    import mutagen
    from types import SimpleNamespace
    path = _mk(tmp_path, "embedded.flac")
    monkeypatch.setattr(mutagen, "File", lambda _: SimpleNamespace(tags={"lyrics": ["[00:03.00]FLAC"]}))
    assert local_files.lyrics_from_path(path) == "[00:03.00]FLAC"


def test_local_lyrics_empty_and_missing(tmp_path):
    path = _mk(tmp_path, "bad.flac")
    assert local_files.lyrics_from_path(path) == ""
    assert local_files.lyrics("local:file:unknown") == ""


@pytest.mark.parametrize("endpoint", ["lyric/list", "track/lyrics", "detail/lyrics"])
@pytest.mark.parametrize("path_form", [False, True])
def test_local_lyric_routes_do_not_forward(tmp_path, monkeypatch, endpoint, path_form):
    from fastapi.testclient import TestClient
    path = _mk(tmp_path, "route.flac")
    from pathlib import Path
    Path(path).with_suffix(".lrc").write_text("[00:01.00]Local", encoding="utf-8")
    local_files.record_files([{"path": path}])
    guid = "local:file:" + local_files.sha1_of_path(path)
    async def no_forward(*args, **kwargs):
        pytest.fail("local lyrics must not reach official backend")
    monkeypatch.setattr(app, "forward_to_upstream", no_forward)
    # detail/lyrics is only exposed as a path route.
    if endpoint == "detail/lyrics" and not path_form:
        return
    url = f"/music/api/v1/{endpoint}"
    with TestClient(app.app) as client:
        response = client.get(url + "/" + guid if path_form else url, params=None if path_form else {"trackGUID": guid})
    body = response.json()
    assert body["code"] == 0
    if endpoint == "lyric/list":
        assert body["data"]["list"][0]["content"] == "[00:01.00]Local"
        assert body["data"]["preferred"]
    else:
        assert body["data"]["lyric"] == "[00:01.00]Local"


@pytest.mark.parametrize("guid", ["local:file:abc", "online:netease:123"])
def test_virtual_metadata_save_has_clear_error(monkeypatch, guid):
    from fastapi.testclient import TestClient
    async def no_forward(*args, **kwargs):
        pytest.fail("virtual metadata must not reach official backend")
    monkeypatch.setattr(app, "forward_to_upstream", no_forward)
    with TestClient(app.app) as client:
        body = client.post("/music/api/v1/track/metadata", json={"guid": guid, "title": "test"}).json()
    assert body["code"] != 0
    assert "虚拟歌曲" in body["msg"]


def test_official_metadata_save_still_forwards(monkeypatch):
    from fastapi.testclient import TestClient
    from fastapi.responses import JSONResponse
    async def forward(request, *_):
        assert (await request.json())["guid"] == "official-guid"
        return JSONResponse({"code": 0, "data": None})
    monkeypatch.setattr(app, "forward_to_upstream", forward)
    monkeypatch.setattr(app, "get_upstream_client", lambda *_: None)
    with TestClient(app.app) as client:
        assert client.post("/music/api/v1/track/metadata", json={"guid": "official-guid"}).json()["code"] == 0


def test_local_lyrics_synced_id3_uses_milliseconds(tmp_path, monkeypatch):
    import mutagen
    from mutagen.id3 import ID3, SYLT
    from types import SimpleNamespace
    tags = ID3()
    tags.add(SYLT(encoding=3, lang="eng", format=2, type=1,
                  text=[("one", 1234), ("two", 61234)]))
    monkeypatch.setattr(mutagen, "File", lambda _: SimpleNamespace(tags=tags))
    assert local_files.lyrics_from_path(_mk(tmp_path, "synced.mp3")) == "[00:01.234]one\n[01:01.234]two"


def test_local_metadata_reports_lyrics(tmp_path):
    from pathlib import Path
    from fastapi.testclient import TestClient
    path = _mk(tmp_path, "metadata.flac")
    Path(path).with_suffix(".lrc").write_text("[00:01.00]Local", encoding="utf-8")
    local_files.record_files([{"path": path}])
    guid = "local:file:" + local_files.sha1_of_path(path)
    with TestClient(app.app) as client:
        body = client.get("/music/api/v1/track/metadata", params={"guid": guid}).json()
    assert body["data"]["hasLyric"] is True
    assert body["data"]["track"]["hasLyric"] is True


def test_local_lyrics_recovers_path_from_daily_bundle(tmp_path, monkeypatch):
    from pathlib import Path
    from fastapi.testclient import TestClient
    path = _mk(tmp_path, "recovered.flac")
    Path(path).with_suffix(".lrc").write_text("[00:01.00]Recovered", encoding="utf-8")
    async def recover(*_):
        return path
    monkeypatch.setattr(app, "_local_daily_path_of", recover)
    with TestClient(app.app) as client:
        body = client.get("/music/api/v1/lyric/list", params={"guid": "local:file:missing-index"}).json()
    assert body["data"]["list"][0]["content"] == "[00:01.00]Recovered"
