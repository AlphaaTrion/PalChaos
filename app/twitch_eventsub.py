"""Twitch EventSub transport and normalization for the local companion."""

import json
import time
import webbrowser
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

ENDPOINT = "wss://eventsub.wss.twitch.tv/ws"
IDENTITY = "https://id.twitch.tv/oauth2"
SUBSCRIPTIONS = {
    "channel.cheer": "bits:read",
    "channel.subscribe": "channel:read:subscriptions",
    "channel.subscription.message": "channel:read:subscriptions",
    "channel.subscription.gift": "channel:read:subscriptions",
    "channel.channel_points_custom_reward_redemption.add": "channel:read:redemptions",
}
KEYRING_SERVICE = "PalChaos Twitch"


class TwitchError(RuntimeError):
    pass


def notification(frame, broadcaster=None, mocked=False):
    """Normalize a version 1 EventSub notification into the companion schema."""
    try:
        meta = frame["metadata"]
        if meta["message_type"] != "notification":
            return None
        payload = frame["payload"]
        sub = payload["subscription"]
        kind = sub["type"]
        if kind not in SUBSCRIPTIONS:
            return None
        if (sub["version"] != "1" or meta["subscription_type"] != kind
                or meta["subscription_version"] != "1"):
            raise ValueError("EventSub subscription metadata mismatch")
        data = payload["event"]
        channel = data["broadcaster_user_id"]
        if not isinstance(channel, str) or not channel.isascii() or not channel.isdecimal():
            raise ValueError("Invalid EventSub broadcaster ID")
        if sub["condition"]["broadcaster_user_id"] != channel or (
            broadcaster is not None and channel != broadcaster
        ):
            raise ValueError("EventSub broadcaster mismatch")
        if kind == "channel.subscribe" and data["is_gift"] is True:
            return None
        anonymous = data.get("is_anonymous", False)
        if type(anonymous) is not bool or (
            kind == "channel.subscribe" and type(data["is_gift"]) is not bool
        ):
            raise ValueError("Invalid EventSub flag")
        event = {
            "provider": "simulated_twitch" if mocked else "twitch",
            "id": meta["message_id"],
            "broadcaster_id": channel,
            "actor": None if anonymous else data.get("user_name"),
        }
        if kind == "channel.cheer":
            event.update(type="bits", amount=data["bits"])
        elif kind == "channel.subscription.gift":
            event.update(type="gift", amount=data["total"], tier=data["tier"])
        elif kind in ("channel.subscribe", "channel.subscription.message"):
            event.update(type="subscription", tier=data["tier"], user_id=data.get("user_id"),
                         is_resub=kind == "channel.subscription.message")
            if event["is_resub"]:
                event["cumulative_months"] = data["cumulative_months"]
        else:
            event.update(type="reward", reward_id=data["reward"]["id"])
        return event
    except (KeyError, TypeError) as error:
        raise ValueError("Malformed EventSub notification") from error


def request_json(url, *, headers=None, form=None, body=None, timeout=8):
    headers = dict(headers or {})
    data = None
    if form is not None:
        data = urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    request = Request(url, data=data, headers=headers)
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        with error:
            try:
                reply = json.load(error)
            except ValueError:
                reply = {}
        return error.code, reply


def credential_store():
    try:
        import keyring
    except ImportError as error:
        raise TwitchError("Install the Twitch dependencies from app/requirements-twitch.txt") from error
    return keyring


class OAuth:
    def __init__(self, client_id, scopes, storage, http=request_json):
        self.client_id = client_id
        self.scopes = frozenset(scopes)
        self.storage = storage
        self.http = http
        self.token = None
        self.broadcaster = None
        self.login = None
        self.validate_at = 0
        self.refresh_token = None

    def save(self, response):
        access = response.get("access_token")
        refresh = response.get("refresh_token")
        if not isinstance(access, str) or not access or not isinstance(refresh, str) or not refresh:
            raise TwitchError("Twitch token response was incomplete")
        self.storage.set_password(KEYRING_SERVICE, self.client_id, refresh)
        self.token, self.refresh_token = access, refresh

    def authorize(self, show=print, sleep=time.sleep, *, open_browser=None):
        scopes = " ".join(sorted(self.scopes))
        status, device = self.http(f"{IDENTITY}/device", form={
            "client_id": self.client_id, "scopes": scopes,
        })
        if status != 200:
            raise TwitchError(f"Twitch device authorization failed (HTTP {status})")
        activation = device["verification_uri"]
        url = urlsplit(activation)
        opened = False
        if (open_browser and url.scheme == "https" and url.netloc == "www.twitch.tv"
                and url.path == "/activate"
                and parse_qs(url.query).get("device-code") == [device["user_code"]]):
            try:
                opened = open_browser(activation)
            except (OSError, webbrowser.Error):
                pass
        if opened:
            show("Twitch opened in your browser. Sign in and approve PalChaos there.")
        else:
            show(f"Open {activation} and enter code {device['user_code']}")
        deadline = time.monotonic() + device["expires_in"]
        interval = max(1, device["interval"])
        while time.monotonic() + interval < deadline:
            sleep(interval)
            status, reply = self.http(f"{IDENTITY}/token", form={
                "client_id": self.client_id, "scopes": scopes, "device_code": device["device_code"],
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
            })
            if status == 200:
                self.save(reply)
                self.ensure_valid()
                return
            message = reply.get("message", reply.get("error"))
            if message == "slow_down" or status == 429:
                interval += 5
            elif message != "authorization_pending":
                raise TwitchError(f"Twitch device authorization failed (HTTP {status})")
        raise TwitchError("Twitch device code expired")

    def refresh(self):
        refresh = self.refresh_token or self.storage.get_password(KEYRING_SERVICE, self.client_id)
        if not refresh:
            raise TwitchError("No Twitch credentials. Run twitch-auth first.")
        status, reply = self.http(f"{IDENTITY}/token", form={
            "client_id": self.client_id, "grant_type": "refresh_token", "refresh_token": refresh,
        })
        if status in {400, 401, 403}:
            raise TwitchError(f"Twitch rejected token refresh (HTTP {status}). Run twitch-auth again.")
        if status != 200:
            raise OSError(f"Twitch token refresh unavailable (HTTP {status})")
        self.save(reply)

    def ensure_valid(self, force=False):
        if self.token and not force and time.monotonic() < self.validate_at:
            return
        if not self.token:
            self.refresh()
        status, identity = self.http(f"{IDENTITY}/validate", headers={"Authorization": f"OAuth {self.token}"})
        if status == 401:
            self.refresh()
            status, identity = self.http(f"{IDENTITY}/validate",
                                         headers={"Authorization": f"OAuth {self.token}"})
        if status >= 500 or status == 429:
            raise OSError(f"Twitch token validation unavailable (HTTP {status})")
        user = identity.get("user_id")
        if (status != 200 or identity.get("client_id") != self.client_id or not user
                or (self.broadcaster is not None and self.broadcaster != user)
                or not self.scopes.issubset(identity.get("scopes") or [])):
            raise TwitchError("Twitch token identity or scopes invalid. Run twitch-auth again.")
        self.broadcaster = user
        self.login = identity.get("login")
        self.validate_at = time.monotonic() + min(3600, max(1, identity["expires_in"] - 30))

    def custom_rewards(self):
        self.ensure_valid()
        query = urlencode({"broadcaster_id": self.broadcaster})
        status, response = self.http(f"https://api.twitch.tv/helix/channel_points/custom_rewards?{query}",
                                     headers={"Authorization": f"Bearer {self.token}", "Client-Id": self.client_id})
        if status != 200 or not isinstance(response.get("data"), list):
            raise TwitchError(f"Could not list custom Channel Points rewards (HTTP {status}).")
        return response["data"]

    def subscribe(self, session_id, kinds):
        for kind in kinds:
            body = {"type": kind, "version": "1",
                    "condition": {"broadcaster_user_id": self.broadcaster},
                    "transport": {"method": "websocket", "session_id": session_id}}
            for attempt in range(2):
                status, _ = self.http("https://api.twitch.tv/helix/eventsub/subscriptions",
                                      headers={"Authorization": f"Bearer {self.token}", "Client-Id": self.client_id},
                                      body=body)
                if status != 401 or attempt:
                    break
                self.ensure_valid(force=True)
            if status >= 500 or status == 429:
                raise OSError(f"Twitch subscription temporarily unavailable for {kind} (HTTP {status})")
            if status != 202:
                raise TwitchError(f"Twitch subscription failed for {kind} (HTTP {status})")


class EventSub:
    """Pollable transport. The companion retains ownership of its SQLite connection."""

    def __init__(self, oauth, kinds, connect, connection_errors):
        self.oauth = oauth
        self.kinds = kinds
        self.connect = connect
        self.connection_errors = connection_errors
        self.socket = None
        self.deadline = 0
        self.keepalive = 0
        self.retry_at = 0
        self.backoff = 1

    def close(self):
        if self.socket is not None:
            socket, self.socket = self.socket, None
            socket.close()

    def open(self, url, subscribe):
        socket = self.connect(url, ping_interval=None, open_timeout=5, close_timeout=1, max_size=262144)
        try:
            welcome = json.loads(socket.recv(timeout=5))
            session = welcome["payload"]["session"]
            timeout = session.get("keepalive_timeout_seconds") or self.keepalive
            if (welcome["metadata"]["message_type"] != "session_welcome"
                    or not isinstance(session["id"], str) or not session["id"]
                    or type(timeout) is not int or not 1 <= timeout <= 600):
                raise TwitchError("Invalid Twitch EventSub welcome")
            if subscribe:
                self.oauth.subscribe(session["id"], self.kinds)
            self.keepalive = timeout
            self.deadline = time.monotonic() + timeout
        except (KeyError, TypeError, ValueError) as error:
            socket.close()
            raise TwitchError("Invalid Twitch EventSub welcome") from error
        except BaseException:
            socket.close()
            raise
        return socket

    def handle(self, frame, emit):
        kind = frame["metadata"]["message_type"]
        if kind == "notification":
            event = notification(frame, self.oauth.broadcaster)
            if event and frame["payload"]["subscription"]["type"] in self.kinds:
                emit(event)
        elif kind == "revocation":
            subscription = frame["payload"]["subscription"]
            reason = subscription.get("status")
            raise TwitchError(f"Twitch revoked the EventSub subscription ({reason}). Check authorization.")
        elif kind == "session_reconnect":
            url = frame["payload"]["session"]["reconnect_url"]
            parsed = urlsplit(url)
            if parsed.scheme != "wss" or parsed.netloc != "eventsub.wss.twitch.tv":
                raise TwitchError("Invalid Twitch EventSub reconnect endpoint")
            old = self.socket
            try:
                self.socket = self.open(url, subscribe=False)
            except (OSError, *self.connection_errors):
                self.retry()
                return
            try:
                # The old socket may have queued notifications during migration.
                while True:
                    queued = json.loads(old.recv(timeout=0))
                    if queued["metadata"]["message_type"] in {"notification", "revocation"}:
                        self.handle(queued, emit)
            except (TimeoutError, *self.connection_errors):
                pass
            finally:
                old.close()

    def poll(self, emit):
        if time.monotonic() < self.retry_at:
            return
        try:
            self.oauth.ensure_valid()
            if self.socket is None:
                self.socket = self.open(ENDPOINT, subscribe=True)
                print("Twitch EventSub connected.", flush=True)
            try:
                raw = self.socket.recv(timeout=0.1)
            except TimeoutError:
                if time.monotonic() >= self.deadline:
                    raise OSError("Twitch EventSub keepalive timed out")
                return
        except (OSError, *self.connection_errors):
            self.retry()
            return
        self.deadline = time.monotonic() + self.keepalive
        self.backoff = 1
        # Callback errors belong to the companion and should stop dispatch.
        try:
            self.handle(json.loads(raw), emit)
        except (KeyError, TypeError, ValueError):
            print("Ignored malformed Twitch EventSub message.", flush=True)

    def retry(self):
        self.close()
        print(f"Twitch EventSub disconnected. Retrying in {self.backoff}s.", flush=True)
        self.retry_at = time.monotonic() + self.backoff
        self.backoff = min(30, self.backoff * 2)


def live_client(client_id, kinds):
    try:
        from websockets.exceptions import WebSocketException
        from websockets.sync.client import connect
    except ImportError as error:
        raise TwitchError("Install the Twitch dependencies from app/requirements-twitch.txt") from error
    oauth = OAuth(client_id, [SUBSCRIPTIONS[kind] for kind in kinds], credential_store())
    return EventSub(oauth, kinds, connect, (WebSocketException,))
