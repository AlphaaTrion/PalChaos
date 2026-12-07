"""Mocked Twitch protocol, OAuth and normalization checks."""

from collections import deque
import json
from pathlib import Path

import pytest

from app import twitch_eventsub as twitch


def cheer():
    return json.loads(Path("app/examples/twitch-cheer.json").read_text())


def frame(kind, **payload):
    return {"metadata": {"message_type": kind}, "payload": payload}


def welcome(name):
    return frame("session_welcome", session={"id": name, "keepalive_timeout_seconds": 10})


@pytest.mark.parametrize(("uri", "browser_ok", "attempted"), [
    ("https://www.twitch.tv/activate?public=true&device-code=TEST", True, True),
    ("https://www.twitch.tv/activate?device-code=TEST", False, True),
    ("https://www.twitch.tv/activate", True, False),
    ("https://elsewhere.example/activate?device-code=TEST", True, False),
])
def test_device_authorization_opens_prefilled_link_or_shows_code(uri, browser_ok, attempted, monkeypatch):
    responses = deque([
        (200, {"verification_uri": uri, "user_code": "TEST", "device_code": "device",
               "expires_in": 600, "interval": 1}),
        (200, {"access_token": "access", "refresh_token": "refresh"}),
    ])
    oauth = twitch.OAuth("client", [], None, http=lambda *args, **kwargs: responses.popleft())
    monkeypatch.setattr(oauth, "save", lambda response: None)
    monkeypatch.setattr(oauth, "ensure_valid", lambda: None)
    messages, opened = [], []

    def browser(url):
        opened.append(url)
        return browser_ok

    oauth.authorize(show=messages.append, sleep=lambda seconds: None, open_browser=browser)
    assert opened == ([uri] if attempted else [])
    assert ("enter code TEST" in messages[0]) == (not (attempted and browser_ok))
    assert not responses


def test_cheer_anonymous_and_mock_namespace():
    message = cheer()
    assert twitch.notification(message, mocked=True) == {
        "provider": "simulated_twitch", "id": "palchaos-mock-cheer-100",
        "broadcaster_id": "100001", "actor": "MockViewer", "type": "bits", "amount": 100,
    }
    message["payload"]["event"]["is_anonymous"] = True
    assert twitch.notification(message)["actor"] is None
    assert twitch.notification(message)["provider"] == "twitch"
    with pytest.raises(ValueError, match="broadcaster mismatch"):
        twitch.notification(message, broadcaster="100002")


def test_gift_bundle_and_reward_use_twitch_payload_fields():
    message = cheer()
    message["metadata"]["subscription_type"] = "channel.subscribe"
    message["payload"]["subscription"]["type"] = "channel.subscribe"
    message["payload"]["event"].update(is_gift=True, tier="1000")
    assert twitch.notification(message) is None
    message["metadata"]["subscription_type"] = "channel.subscription.gift"
    message["payload"]["subscription"]["type"] = "channel.subscription.gift"
    message["payload"]["event"].update(total=5)
    assert twitch.notification(message)["amount"] == 5
    message["metadata"]["subscription_type"] = "channel.channel_points_custom_reward_redemption.add"
    message["payload"]["subscription"]["type"] = message["metadata"]["subscription_type"]
    message["payload"]["event"]["reward"] = {"id": "reward-123", "title": "Example"}
    assert twitch.notification(message)["reward_id"] == "reward-123"


class Socket:
    def __init__(self, *frames):
        self.frames = deque(frames)
        self.closed = False

    def recv(self, *, timeout):
        if not self.frames:
            raise TimeoutError
        value = self.frames.popleft()
        if isinstance(value, Exception):
            raise value
        return json.dumps(value)

    def close(self):
        self.closed = True


class Identity:
    broadcaster = "100001"

    def __init__(self):
        self.subscriptions = []

    def ensure_valid(self):
        pass

    def subscribe(self, session, kinds):
        self.subscriptions.append((session, kinds))


class Closed(Exception):
    pass


def test_welcome_keepalive_migration_disconnect_and_revocation(monkeypatch):
    now = 100
    monkeypatch.setattr(twitch.time, "monotonic", lambda: now)
    url = twitch.ENDPOINT + "?reconnect=test"
    initial = Socket(welcome("initial"), frame("session_keepalive"),
                     frame("session_reconnect", session={"reconnect_url": url}), cheer())
    migrated = Socket(welcome("migrated"), Closed())
    reconnected = Socket(welcome("reconnected"), frame("revocation", subscription={
        "status": "authorization_revoked"}))
    connections = deque([initial, migrated, reconnected])
    urls = []

    def connect(endpoint, **options):
        assert options["ping_interval"] is None
        if endpoint == url:
            assert not initial.closed
        urls.append(endpoint)
        return connections.popleft()

    oauth = Identity()
    kinds = ("channel.cheer",)
    client = twitch.EventSub(oauth, kinds, connect, (Closed,))
    events = []
    client.poll(events.append)
    assert oauth.subscriptions == [("initial", kinds)]
    assert client.deadline == 110
    now = 108
    client.poll(events.append)
    assert client.deadline == 118
    assert urls == [twitch.ENDPOINT, url]
    assert initial.closed and len(events) == 1
    assert oauth.subscriptions == [("initial", kinds)]
    client.poll(events.append)
    assert migrated.closed
    client.poll(events.append)
    assert len(urls) == 2
    now = 109
    with pytest.raises(twitch.TwitchError, match="authorization_revoked"):
        client.poll(events.append)
    assert oauth.subscriptions == [("initial", kinds), ("reconnected", kinds)]


def test_keepalive_timeout_retries(monkeypatch):
    now = 0
    monkeypatch.setattr(twitch.time, "monotonic", lambda: now)
    socket = Socket(welcome("test"))
    client = twitch.EventSub(Identity(), ("channel.cheer",), lambda *_, **__: socket, (Closed,))
    client.poll(lambda _: None)
    now = 9
    client.poll(lambda _: None)
    assert not socket.closed
    now = 10
    client.poll(lambda _: None)
    assert socket.closed
    assert client.retry_at == 11


class Store:
    def __init__(self):
        self.saved = "refresh-0"

    def get_password(self, service, client):
        assert (service, client) == (twitch.KEYRING_SERVICE, "client")
        return self.saved

    def set_password(self, service, client, value):
        assert (service, client) == (twitch.KEYRING_SERVICE, "client")
        self.saved = value


def test_oauth_refresh_rotation_validation_and_helix_request():
    store = Store()
    calls = []
    responses = deque([
        (200, {"access_token": "access-1", "refresh_token": "refresh-1"}),
        (401, {}),
        (200, {"access_token": "access-2", "refresh_token": "refresh-2"}),
        (200, {"client_id": "client", "user_id": "100001", "scopes": ["bits:read"], "expires_in": 7200}),
        (202, {}),
    ])

    def http(url, **kwargs):
        calls.append((url, kwargs))
        return responses.popleft()

    oauth = twitch.OAuth("client", ["bits:read"], store, http)
    oauth.ensure_valid()
    oauth.ensure_valid()
    oauth.subscribe("socket", ["channel.cheer"])
    assert store.saved == "refresh-2"
    assert calls[2][1]["form"]["refresh_token"] == "refresh-1"
    assert calls[4][1] == {
        "headers": {"Authorization": "Bearer access-2", "Client-Id": "client"},
        "body": {"type": "channel.cheer", "version": "1",
                 "condition": {"broadcaster_user_id": "100001"},
                 "transport": {"method": "websocket", "session_id": "socket"}},
    }
    assert not responses
