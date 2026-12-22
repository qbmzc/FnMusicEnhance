"""在线音乐的鉴权、用户数据保护、翻页与官方后端中断。"""
from __future__ import annotations

import json
import os

import httpx
import pytest
from fastapi.testclient import TestClient

from proxy import app as proxy_app
from proxy import recommend as dailyrec

app = proxy_app.app
GUID = "online:netease:228908"
STREAM = f"/music/api/v1/track/stream?guid={GUID}"
COOKIE = {"Cookie": "music-token=good"}


class Upstream:
    def __init__(self):
        self.mode = "ok"
        self.requests: list[httpx.Request] = []

    def count(self, suffix: str) -> int:
        return sum(r.url.path.endswith(suffix) for r in self.requests)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.mode == "down":
            raise httpx.ConnectError("down", request=request)
        if self.mode == "slow":
            raise httpx.ReadTimeout("slow", request=request)
        path = request.url.path
        if path.endswith("/user/me"):
            if self.mode == "me500":
                return httpx.Response(500)
            if "music-token=good" not in request.headers.get("cookie", ""):
                return httpx.Response(200, json={"code": 99999, "msg": "INVALID TOKEN"})
            return httpx.Response(200, json={"code": 0, "data": {"guid": "u1"}})
        if path.endswith("/list"):
            page = request.url.params.get("page", "1")
            return httpx.Response(200, json={
                "code": 0, "data": {"list": [{"guid": f"official-{page}"}], "total": 2}})
        return httpx.Response(200, json={"code": 0, "msg": "", "data": None})


@pytest.fixture
def upstream(monkeypatch, tmp_path):
    handler = Upstream()
    monkeypatch.setenv("FNMUSIC_STREAM_AUTH", "true")
    monkeypatch.setenv("FNMUSIC_LOCAL_DAILY_ENABLED", "false")
    monkeypatch.setitem(proxy_app.CONF, "daily_enabled", False)
    app.state.upstream_client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://unix")
    app.state.musicbox_client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(404)), base_url="http://mb")
    return handler


@pytest.fixture
def client(upstream):
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture
def cached_song():
    root = proxy_app.media_cache_root()
    os.makedirs(root, exist_ok=True)
    path = os.path.join(root, proxy_app.cache_safe_guid(GUID) + ".mp3")
    with open(path, "wb") as f:
        f.write(b"ID3" + b"x" * 4000)
    proxy_app._write_media_cache_meta(GUID, path, "jymaster", {})
    return path


def test_stream_requires_login(client, cached_song):
    r = client.get(STREAM)
    assert (r.status_code, r.json()["code"]) == (401, 99999)
    assert client.get(STREAM.replace(GUID, "local:file:abc")).status_code == 401
    assert client.get(STREAM, headers=COOKIE).status_code == 200


def test_stream_login_is_checked_once_for_many_ranges(client, upstream, cached_song):
    for _ in range(5):
        assert client.get(STREAM, headers={**COOKIE, "Range": "bytes=0-9"}).status_code == 206
    assert upstream.count("/user/me") == 1
    # 缓存按凭据区分，不能被其他人蹭到
    assert client.get(STREAM, headers={"Cookie": "music-token=bad"}).status_code == 401


def test_stream_survives_backend_restart_only_for_confirmed_login(
        client, upstream, cached_song, monkeypatch):
    assert client.get(STREAM, headers=COOKIE).status_code == 200
    monkeypatch.setattr(proxy_app, "_STREAM_AUTH_TTL_S", 0.0)
    upstream.mode = "down"
    assert client.get(STREAM, headers=COOKIE).status_code == 200
    assert client.get(STREAM, headers={"Cookie": "music-token=x"}).status_code == 503


def test_unconfirmed_identity_cannot_write_shared_favorites(client, upstream):
    for mode in ("me500", "down", "slow"):
        upstream.mode = mode
        r = client.post("/music/api/v1/favorite-track/create", json={"trackGUID": GUID})
        assert r.status_code == 503
    assert not os.path.exists(proxy_app.user_fav_path("shared"))


def test_lists_keep_official_items_when_identity_unknown(client, upstream):
    upstream.mode = "me500"
    for name in ("favorite-track", "play-history", "playlist"):
        r = client.get(f"/music/api/v1/{name}/list", headers=COOKIE)
        assert [x["guid"] for x in r.json()["data"]["list"]] == ["official-1"]


def test_corrupt_favorites_are_preserved(client):
    path = proxy_app.user_fav_path("u1")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    broken = '{"items":[{"guid":"online:netease:1"},'
    with open(path, "w", encoding="utf-8") as f:
        f.write(broken)
    r = client.post("/music/api/v1/favorite-track/create", json={"trackGUID": GUID}, headers=COOKIE)
    assert r.json()["code"] == 0
    kept = [n for n in os.listdir(os.path.dirname(path)) if ".corrupt-" in n]
    assert len(kept) == 1
    with open(os.path.join(os.path.dirname(path), kept[0]), encoding="utf-8") as f:
        assert f.read() == broken
    assert [x["guid"] for x in proxy_app.load_online_favorites("u1")] == [GUID]


def test_unreadable_favorites_are_not_overwritten(client, monkeypatch):
    assert proxy_app.save_online_favorites("u1", [{"guid": "online:netease:1"}])
    real_open = open

    def deny(path, mode="r", *args, **kwargs):
        if str(path).endswith("u1.json") and "r" in mode:
            raise PermissionError("denied")
        return real_open(path, mode, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr("builtins.open", deny)
        for action in ("create", "delete"):
            r = client.post(f"/music/api/v1/favorite-track/{action}",
                            json={"trackGUID": GUID}, headers=COOKIE)
            assert r.json()["code"] != 0
    assert [x["guid"] for x in proxy_app.load_online_favorites("u1")] == ["online:netease:1"]


@pytest.mark.parametrize("name", ["favorite-track", "play-history"])
def test_online_items_appear_only_on_first_page(client, name):
    proxy_app.save_online_favorites("u1", [{"guid": GUID, "createdAt": 1}])
    dailyrec.save_online_play_history("u1", [
        {"guid": GUID, "playedAt": 1, "track": {"title": "t", "artist": "a"}}])
    seen, totals = [], set()
    for page in (1, 2):
        data = client.get(f"/music/api/v1/{name}/list?page={page}&size=1",
                          headers=COOKIE).json()["data"]
        seen += [x["guid"] for x in data["list"]]
        totals.add(data["total"])
    assert sorted(seen) == sorted([GUID, "official-1", "official-2"])
    assert totals == {3}


def test_delete_history_splits_online_and_official(client, upstream):
    other = "online:netease:2"
    dailyrec.save_online_play_history("u1", [{"guid": GUID}, {"guid": other}])
    url = "/music/api/v1/play-history/delete"
    assert client.post(url, json={"trackGUIDs": [GUID]}).json()["code"] == 99999
    assert len(dailyrec.load_online_play_history("u1")) == 2

    assert client.post(url, json={"trackGUIDs": [GUID, "abc"]}, headers=COOKIE).json()["code"] == 0
    assert [x["guid"] for x in dailyrec.load_online_play_history("u1")] == [other]
    sent = [r for r in upstream.requests if r.url.path == url]
    assert [json.loads(r.content) for r in sent] == [{"trackGUIDs": ["abc"]}]

    client.post(url, json={"trackGUIDs": [other]}, headers=COOKIE)
    assert dailyrec.load_online_play_history("u1") == []
    assert upstream.count("play-history/delete") == 1


@pytest.mark.parametrize("mode,status", [("down", 502), ("slow", 504)])
def test_backend_outage_is_reported_cleanly(client, upstream, mode, status):
    upstream.mode = mode
    for path in ("search/track?keyword=abc", "search/suggest?keyword=abc", "playlist/list",
                 "favorite-track/list", "play-history/list"):
        r = client.get(f"/music/api/v1/{path}", headers=COOKIE)
        assert (r.status_code, r.json()["code"]) == (status, status), path
    # 中断期间的空结果不能留在缓存里
    entry = proxy_app._SEARCH_CACHE.get("abc")
    assert entry is None or entry["task"].done()
