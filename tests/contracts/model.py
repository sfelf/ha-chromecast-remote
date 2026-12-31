"""Replay shared cases to find wrong or contradictory expectations.

This is test code. Consumers use `contracts/v1/cases.json` and never import this
module. Expected results are written by hand from the documented rules.
"""

import copy
import json
import math
from collections.abc import Iterator
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.validators import extend

from tests.contracts.support import schema, valid

MESSAGE_BYTES = 16_384
OLDEST_MS = 60_000
FUTURE_MS = 5_000
REMEMBER_MS = 600_000
OPTIONAL = ("title", "position_seconds", "duration_seconds")
RETRYABLE = {"DEVICE_OFFLINE", "STALE_BINDING", "MEDIA_CHANGED", "EXECUTION_FAILED"}

SAFE_NAMES = {
    *("device-view", "control-intent", "control-result", "companion-report"),
    *("accepted", "partial", "ignored", "rejected", "sent", "confirmed", "failed"),
    *("unknown", "waiting", "duplicate"),
    *schema("control-result")["properties"]["code"]["enum"],
}
REMOVED = "[removed]"

Message = dict[str, Any]


class Rejection(Exception):
    """Carry only a safe code, never the rejected value."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# A schema alone counts 1.0 as an integer, so HA's receivers use a stricter type.
StrictValidator = extend(  # type: ignore[no-untyped-call]
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda _, value: type(value) is int
    ),
)


def structure(contract: str, message: Message, definition: str | None = None) -> bool:
    source = schema(contract)
    if definition:
        source = {"$ref": f"#/$defs/{definition}", "$defs": source["$defs"]}
    return bool(StrictValidator(source).is_valid(message))


def unique(pairs: list[tuple[str, Any]]) -> Message:
    if len({name for name, _ in pairs}) != len(pairs):
        raise ValueError
    return dict(pairs)


def finite(text: str) -> float:
    number = float(text)
    if not math.isfinite(number):
        raise ValueError
    return number


def same(one: object, other: object) -> bool:
    """Compare JSON values and types. Python alone counts True and 1.0 as 1."""
    return json.dumps(one, sort_keys=True) == json.dumps(other, sort_keys=True)


def redact(value: object) -> str:
    """Keep only counts and names from a fixed list. Never decode or repair."""
    if type(value) is int and 0 <= value < 1_000_000:
        return str(value)
    return value if isinstance(value, str) and value in SAFE_NAMES else REMOVED


def diagnostic(*values: object) -> str:
    return " ".join(redact(value) for value in values)


def refuse(_: str) -> None:
    raise ValueError


def parse(raw: bytes) -> Message:
    """Read untrusted bytes without accepting an ambiguous form."""
    try:
        if len(raw) > MESSAGE_BYTES:
            raise ValueError
        message = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=unique,
            parse_float=finite,
            parse_constant=refuse,
        )
        # An unpaired surrogate can be escaped in JSON but is not valid text.
        json.dumps(message, ensure_ascii=False).encode("utf-8")
    except ValueError, RecursionError:
        raise Rejection("INVALID_MESSAGE") from None
    if not isinstance(message, dict):
        raise Rejection("INVALID_MESSAGE")
    return message


def check(contract: str, message: Message) -> None:
    version = message.get("version")
    if type(version) is int and version != 1:
        raise Rejection("UNSUPPORTED_VERSION")
    definition = "core" if contract == "companion-report" else None
    if not structure(contract, message, definition):
        raise Rejection("INVALID_MESSAGE")


def accept_playback(message: Message, now: int) -> tuple[Message, list[str]]:
    """Keep the core and each optional field that is valid on its own."""
    playback = copy.deepcopy(message["playback"])
    sampled = message["sampled_at_ms"]
    fresh = now - OLDEST_MS <= sampled <= now + FUTURE_MS
    dropped = []
    for name in OPTIONAL:
        if name not in playback:
            continue
        keep = playback["state"] != "idle"
        keep = keep and structure("companion-report", playback[name], name)
        if name == "position_seconds":
            keep = keep and fresh
        elif name == "duration_seconds":
            keep = keep and playback[name] >= playback.get("position_seconds", 0)
        if not keep:
            del playback[name]
            dropped.append(name)
    if "position_seconds" in playback:
        playback["sampled_at_ms"] = sampled
    return playback, dropped


def capability(supported: bool | None, reason: str | None = None) -> Message:
    if reason is None:
        return {"supported": supported, "available": True}
    return {"supported": supported, "available": False, "reason": reason}


def capabilities(device: Message) -> Message:
    links, playback = device["links"], device["playback"] or {}

    def link(name: str, unknown: bool | None) -> Message:
        state = links[name]
        if state == "not_configured":
            return capability(unknown, "NOT_CONFIGURED")
        if state == "conflict":
            return capability(unknown, "BINDING_CONFLICT")
        if state == "disconnected" or device["power"] != "on":
            return capability(True, "DEVICE_OFFLINE")
        return capability(True)

    def reported(name: str) -> Message:
        source = link("companion", None)
        if source["available"] and name not in playback:
            return capability(True, "NOT_REPORTED")
        return source

    return {
        "navigation.tap": link("remote", True),
        "navigation.long_press": link("remote", True),
        "playback.state": reported("state"),
        "playback.metadata": reported("title"),
        "playback.position": reported("position_seconds"),
        # No v1 action can seek, whatever playback details are known.
        "playback.seek": capability(False, "UNSUPPORTED"),
    }


def present(value: Message | None) -> str:
    if value is None:
        return "blocked"
    if value["supported"] and value["available"]:
        return "enabled"
    if value["reason"] == "NOT_CONFIGURED":
        return "setup"
    if value["supported"] is None:
        return "blocked"
    return "disabled" if value["supported"] else "hidden"


def receive(contract: str, raw: bytes, now: int) -> Message:
    """Decide on one message without any earlier state."""
    try:
        message = parse(raw)
        check(contract, message)
    except Rejection as error:
        return {"decision": "rejected", "code": error.code}
    if contract == "companion-report":
        _, dropped = accept_playback(message, now)
        if dropped:
            return {"decision": "partial", "dropped": dropped}
    return {"decision": "accepted"}


def leaves(value: object, path: str = "") -> Iterator[tuple[str, object]]:
    if isinstance(value, dict) and value:
        for name, item in value.items():
            yield from leaves(item, f"{path}/{name}")
    elif value != {}:
        yield path, value


class World:
    """Hold trusted state for HA and one dashboard, and apply one event at a time."""

    def __init__(self, initial: Message, clock_ms: int) -> None:
        self.now = clock_ms
        self.state = copy.deepcopy(initial)
        self.intents: dict[str, Message] = {}
        self.last_result: dict[str, tuple[int, Message]] = {}
        self.views: dict[str, Message] = {}
        self.effects: Message = {}

    def apply(self, step: Message) -> Message:
        """Return the decision, side effects and every changed state value."""
        before = dict(leaves(self.state))
        self.effects = {"results": [], "dispatches": [], "intents": []}
        try:
            outcome = getattr(self, f"on_{step['event']}")(step) or {}
        except Rejection as error:
            outcome = {"decision": "rejected", "code": error.code}
        after = dict(leaves(self.state))
        changes = {
            path: after.get(path)
            for path in before.keys() | after.keys()
            if before.get(path) != after.get(path)
        }
        found = {"decision": "done", **outcome, **self.effects, "changes": changes}
        return {name: value for name, value in found.items() if value not in ([], {})}

    # Home Assistant: trusted changes

    def on_advance(self, step: Message) -> None:
        self.now += step["ms"]

    def on_rename(self, step: Message) -> None:
        self.state["devices"][step["device"]]["name"] = step["name"]

    def on_move(self, step: Message) -> None:
        """A room or address change is not part of the identity."""

    def on_restart_companion(self, step: Message) -> None:
        """HA keeps the accepted sequence. The companion must continue above it."""

    def on_set_power(self, step: Message) -> None:
        self.state["devices"][step["device"]]["power"] = step["power"]
        self.cancel_invalid(step["device"])

    def on_set_link(self, step: Message) -> None:
        self.state["devices"][step["device"]]["links"][step["link"]] = step["state"]

    def on_set_permission(self, step: Message) -> None:
        allowed = set(self.state["callers"][step["caller"]])
        change = allowed.add if step["allowed"] else allowed.discard
        change(step["device"])
        self.state["callers"][step["caller"]] = sorted(allowed)

    def on_reassign(self, step: Message) -> None:
        """Advance the generation, which ends all work for the old association."""
        device = self.state["devices"][step["device"]]
        device.update(generation=device["generation"] + 1, sequence=None, playback=None)
        # Any companion pairing belonged to the old association.
        device["links"]["companion"] = "not_configured"
        self.cancel_invalid(step["device"])

    def on_restore(self, step: Message) -> None:
        for device in self.state["devices"]:
            self.on_reassign({"device": device})

    def on_replace(self, step: Message) -> None:
        old = self.state["devices"].pop(step["device"])
        self.state["devices"][step["replacement"]] = {
            **old,
            "links": {**old["links"], "companion": "not_configured"},
            "generation": 1,
            "revision": 0,
            "sequence": None,
            "playback": None,
        }
        self.cancel_invalid(step["device"])

    def on_pair(self, step: Message) -> None:
        # A device has one companion, so a new pairing ends the earlier one.
        for source, pairing in list(self.state["sources"].items()):
            if pairing["device"] == step["device"]:
                del self.state["sources"][source]
        # An installation serves one device, so moving it ends its old pairing.
        if step["source"] in self.state["sources"]:
            self.on_unpair(step)
        self.on_reassign(step)
        device = self.state["devices"][step["device"]]
        device["links"]["companion"] = "connected"
        self.state["sources"][step["source"]] = {
            "device": step["device"],
            "generation": device["generation"],
        }

    def on_unpair(self, step: Message) -> None:
        pairing = self.state["sources"].pop(step["source"])
        device = self.state["devices"].get(pairing["device"])
        # A replaced device or a newer generation has already ended the pairing.
        if device and device["generation"] == pairing["generation"]:
            self.on_reassign(pairing)

    def on_capture(self, step: Message) -> Message:
        """Publish the current view. The revision advances with the capture."""
        device = self.state["devices"][step["device"]]
        device["revision"] += 1
        view = {
            "version": 1,
            "device_id": step["device"],
            **{name: device[name] for name in ("generation", "revision", "name")},
            **{name: copy.deepcopy(device[name]) for name in ("links", "power")},
            "capabilities": capabilities(device),
        }
        if device["playback"] and view["capabilities"]["playback.state"]["available"]:
            view["playback"] = copy.deepcopy(device["playback"])
        return {"view": view}

    # Home Assistant: untrusted messages

    def on_report(self, step: Message) -> Message:
        pairing = self.state["sources"].get(step["source"])
        if pairing is None:
            raise Rejection("PERMISSION_DENIED")
        device = self.state["devices"].get(pairing["device"])
        if device is None or device["generation"] != pairing["generation"]:
            raise Rejection("STALE_BINDING")
        message = parse(step["raw"])
        check("companion-report", message)
        accepted = device["sequence"]
        if accepted is not None and message["sequence"] <= accepted:
            late = message["sequence"] < accepted
            return {"decision": "rejected" if late else "ignored"}
        playback, dropped = accept_playback(message, self.now)
        device.update(sequence=message["sequence"], playback=playback)
        if dropped:
            return {"decision": "partial", "dropped": dropped}
        return {"decision": "accepted"}

    def on_intent(self, step: Message) -> Message:
        message = parse(step["raw"])
        request = message.get("request_id")
        if not valid("control-intent", request, "uuid"):
            raise Rejection("INVALID_MESSAGE")
        key = f"{step['connection']}:{request}"
        self.forget_old_requests()
        if key in self.intents:
            return self.repeated(key, message)
        self.intents[key] = {"message": message, "caller": step["caller"]}
        try:
            check("control-intent", message)
        except Rejection as error:
            return self.reject(key, error.code)
        if code := self.blocked(key):
            return self.reject(key, code)
        self.state["requests"][key] = "waiting"
        return {"decision": "waiting"}

    def on_dispatch(self, step: Message) -> Message:
        """Recheck everything, then hand the press to the device once."""
        key = f"{step['connection']}:{step['request']}"
        if self.state["requests"].get(key) != "waiting":
            return {"decision": "ignored"}
        if code := self.blocked(key):
            return self.reject(key, code)
        message = self.intents[key]["message"]
        self.effects["dispatches"].append(
            {
                "device_id": message["device_id"],
                "action": message["action"],
                "press": message["arguments"]["press"],
            }
        )
        self.finish(key, step["outcome"], step.get("code"))
        return {"decision": step["outcome"]}

    def on_observe(self, step: Message) -> Message:
        """Apply later evidence about a dispatched request."""
        key = f"{step['connection']}:{step['request']}"
        if self.state["requests"].get(key) != "sent":
            return {"decision": "ignored"}
        self.finish(key, step["outcome"], step.get("code"))
        return {"decision": step["outcome"]}

    def on_close(self, step: Message) -> None:
        """End the scope of the connection's requests without dispatching them."""
        for key in [
            key for key in self.intents if key.startswith(f"{step['connection']}:")
        ]:
            self.forget(key)

    def forget(self, key: str) -> None:
        self.intents.pop(key, None)
        self.last_result.pop(key, None)
        self.state["requests"].pop(key, None)

    def forget_old_requests(self) -> None:
        for key, (finished, _) in list(self.last_result.items()):
            if self.now - finished > REMEMBER_MS:
                self.forget(key)

    def repeated(self, key: str, message: Message) -> Message:
        request = key.split(":", 1)[1]
        if not same(message, self.intents[key]["message"]):
            self.effects["results"].append(
                {
                    "version": 1,
                    "request_id": request,
                    "outcome": "rejected",
                    "code": "REQUEST_CONFLICT",
                    "retryable": False,
                }
            )
            return {"decision": "rejected", "code": "REQUEST_CONFLICT"}
        if key in self.last_result:
            self.effects["results"].append(self.last_result[key][1])
        return {"decision": "duplicate"}

    def blocked(self, key: str) -> str | None:
        message, caller = self.intents[key]["message"], self.intents[key]["caller"]
        device = self.state["devices"].get(message["device_id"])
        allowed = self.state["callers"].get(caller, [])
        if device is None or message["device_id"] not in allowed:
            return "PERMISSION_DENIED"
        if message["generation"] != device["generation"]:
            return "STALE_BINDING"
        long = message["arguments"]["press"] == "long"
        name = "navigation.long_press" if long else "navigation.tap"
        reason: str | None = capabilities(device)[name].get("reason")
        return reason

    def cancel_invalid(self, device: str) -> None:
        for key, status in list(self.state["requests"].items()):
            if status != "waiting":
                continue
            if self.intents[key]["message"]["device_id"] != device:
                continue
            if code := self.blocked(key):
                self.finish(key, "rejected", code)

    def reject(self, key: str, code: str) -> Message:
        self.finish(key, "rejected", code)
        return {"decision": "rejected", "code": code}

    def finish(self, key: str, outcome: str, code: str | None = None) -> None:
        result: Message = {
            "version": 1,
            "request_id": key.split(":", 1)[1],
            "outcome": outcome,
            "retryable": code in RETRYABLE,
        }
        if code:
            result["code"] = code
        self.state["requests"][key] = outcome
        self.last_result[key] = (self.now, result)
        self.effects["results"].append(result)

    # Dashboard

    @property
    def board(self) -> Message:
        board: Message = self.state["dashboard"]
        return board

    def show(self, view: Message) -> None:
        device = view["device_id"]
        old = self.views.get(device)
        if old and any(old[name] != view[name] for name in ("generation", "power")):
            self.cancel_pending(device)
        self.views[device] = view
        self.board["views"][device] = view["revision"]

    def cancel_pending(self, device: str) -> None:
        """Stop a hold. Requests already sent still wait for their results."""
        if self.board["selected"] == device:
            self.board["hold"] = None

    def on_subscribe(self, step: Message) -> Message:
        views = [view for view in step["messages"] if valid("device-view", view)]
        self.views = {}
        self.board.update(subscription=step["subscription"], views={}, hold=None)
        for view in views:
            self.show(view)
        if self.board["selected"] not in self.views:
            self.board["selected"] = None
        complete = len(views) == len(step["messages"])
        return {"decision": "accepted" if complete else "partial"}

    def on_disconnect(self, step: Message) -> None:
        self.board.update(subscription=None, hold=None, pending={})

    def on_view(self, step: Message) -> Message:
        message = step["message"]
        if step["subscription"] != self.board["subscription"]:
            return {"decision": "ignored"}
        check("device-view", message)
        shown = self.board["views"].get(message["device_id"])
        if shown is not None and message["revision"] <= shown:
            return {"decision": "ignored"}
        self.show(message)
        return {"decision": "accepted"}

    def on_select(self, step: Message) -> None:
        self.board.update(selected=step["device"], hold=None)

    def on_present(self, step: Message) -> Message:
        return {"presentation": self.shown(step["device"], step["capability"])}

    def shown(self, device: str | None, name: str) -> str:
        """Keep the layout but block every action without a current view."""
        if self.board["subscription"] is None or device not in self.views:
            return "blocked"
        return present(self.views[device]["capabilities"].get(name))

    def on_press(self, step: Message) -> Message:
        """Create one intent for the selected device if its view allows it."""
        selected = self.board["selected"]
        long = step["press"] == "long"
        name = "navigation.long_press" if long else "navigation.tap"
        if self.shown(selected, name) != "enabled":
            return {"decision": "blocked"}
        view = self.views[selected]
        self.board["pending"][step["request"]] = "pending"
        self.effects["intents"].append(
            {
                "version": 1,
                "device_id": view["device_id"],
                "generation": view["generation"],
                "request_id": step["request"],
                "action": step["action"],
                "arguments": {"press": step["press"]},
            }
        )
        return {"decision": "accepted"}

    def on_hold(self, step: Message) -> None:
        self.board["hold"] = step["action"]

    def on_hold_tick(self, step: Message) -> Message:
        action = self.board["hold"]
        if action is None:
            return {"decision": "blocked"}
        return self.on_press({**step, "action": action, "press": "tap"})

    def on_result(self, step: Message) -> Message:
        message = step["message"]
        check("control-result", message)
        request, pending = message["request_id"], self.board["pending"]
        if message.get("code") == "REQUEST_CONFLICT":
            # The ID belongs to the first request, whose outcome is still open.
            return {"decision": "warned"}
        if pending.get(request) not in ("pending", "sent"):
            return {"decision": "ignored"}
        if pending[request] == "sent" and message["outcome"] in ("sent", "rejected"):
            return {"decision": "ignored"}
        pending[request] = message["outcome"]
        return {"decision": "accepted"}
