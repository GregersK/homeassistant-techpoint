from __future__ import annotations
from typing import Any, Callable, Dict, Mapping
from datetime import timedelta
import asyncio
import logging
import time

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
    UpdateFailed,
)

from .api.base_client import ControllerUnreachable
from .util import normalize_id

_LOGGER = logging.getLogger(__name__)

# Seconds until a failed data type is tried again (by consecutive failures), so a
# transient glitch heals itself. Capped at the last value.
_RETRY_BACKOFF_S = (5, 10, 30, 60, 120, 300)

# How long a data type may keep failing before its last known values are cleared
# (entities then show unavailable/unknown). A single failed request never blanks
# entities; a real outage still shows within this time.
_STALE_AFTER_S = 30.0

# How often to try a controller that doesn't answer at all.
_UNREACHABLE_RETRY_S = 10.0

# Data types fetched per poll group; each group has its own interval option.
POLL_GROUPS: dict[str, tuple[str, ...]] = {
    "doors": ("doors",),
    "inputs": ("io_inputs",),
    "outputs": ("io_outputs",),
    "areas": ("areas",),
    "zones": ("zones",),
    "controller": ("global_door_control", "threat_level"),
    "info": ("api_info", "cardholders_meta"),
}
_KEY_GROUP = {key: group for group, keys in POLL_GROUPS.items() for key in keys}
_INFO_INTERVAL_S = 900

# Time-critical: polled first, and never held back by the other data types.
_PRIORITY_KEY = "io_inputs"

# The next tick is scheduled to whole seconds (minus HA's random sub-second
# offset), so it can fire slightly before a data type is due.
_DUE_TOLERANCE_S = 1.0
# Bounds on the time between wake-ups. One with nothing due sends nothing.
_MIN_WAIT_S = 0.5
_MAX_WAIT_S = 60.0

# After fetching a data type that isn't time-critical, leave the controller alone for
# this many times its response time before the next one. Those polls then take at most
# about 15% of its time: a slow controller is polled less often instead of overloaded.
_REST_FACTOR = 6.0

# The controller carries out a command after it has answered it, so the new state is
# read back this long after the command, until it shows (then polling takes over).
_CONFIRM_DELAYS_S = (0.5, 1.0, 2.0)
# At most one such read per second, however many commands a scene sends.
_CONFIRM_SPACING_S = 1.0

# Webhook events: wait for the rest of a burst, and read each type at most this often.
_EVENT_DELAY_S = 0.5
_EVENT_SPACING_S = 5.0

# Where each fetched key ends up in coordinator.data, and its value when empty.
_DATA_DEFAULTS: dict[str, Any] = {
    "doors": [],
    "areas": [],
    "zones": [],
    "io_inputs": [],
    "io_outputs": [],
    "api_info": {},
    "cardholder_count": None,
    "global_door_control_active": None,
    "threat_level": None,
}
_DATA_KEY = {
    "cardholders_meta": "cardholder_count",
    "global_door_control": "global_door_control_active",
}


def _to_data(key: str, val: Any) -> Any:
    """Convert a response to the value stored in coordinator.data."""
    if key == "cardholders_meta":
        return val.get("count") if isinstance(val, dict) else None
    if key == "global_door_control":
        return (val or {}).get("status", {}).get("active")
    if key == "threat_level":
        return (val or {}).get("currentThreatLevel", {}).get("level")
    return val or _DATA_DEFAULTS[key]


def _item(value: Any, item_id: Any) -> Any:
    """The record with item_id in a list of records, or the value itself."""
    if item_id is None:
        return value
    return next((r for r in value or [] if str(normalize_id(r.get("id"))) == str(item_id)), None)


class TechPointCoordinator(DataUpdateCoordinator[Dict[str, Any]]):
    """Polls the controller with as few requests as possible.

    Every data type is due on its own schedule and is only fetched while an enabled
    entity uses it (the entity's coordinator context). A wake-up fetches a single data
    type, so neither the inputs nor a command ever waits behind a burst of polls.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client,
        name: str,
        intervals: Mapping[str, int],
    ) -> None:
        self._intervals: dict[str, float] = {
            group: float(max(1, int(intervals.get(group, 60)))) for group in POLL_GROUPS
        }
        self._intervals["info"] = float(_INFO_INTERVAL_S)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=name,
            update_interval=timedelta(seconds=min(self._intervals.values())),
            # Entities are only written when something changed, not on every poll.
            always_update=False,
        )
        self.client = client
        # Called after each poll, also when nothing changed.
        self.on_polled: Callable[[], None] | None = None
        self._poll_lock = asyncio.Lock()
        # Monotonic time at which each key is due / was last fetched.
        self._due: dict[str, float] = {}
        self._fetched_at: dict[str, float] = {}
        self._rest_until = 0.0
        # Keys asked for by a command, a webhook event or a refresh service call.
        self._requested: set[str] = set()
        self._request_timer: CALLBACK_TYPE | None = None
        # key -> ({commanded item: its value before the command}, delays left)
        self._confirming: dict[str, tuple[dict[Any, Any], tuple[float, ...]]] = {}
        # A failing key backs off and retries on its own; it is never disabled.
        self._fail_count: dict[str, int] = {}
        self._failing_since: dict[str, float] = {}
        self._unreachable_since: float | None = None
        self._outage_shown = False
        # Keys whose fetch succeeded on the most recent poll. Used to gate
        # stale-entity cleanup so a failed or skipped fetch is never mistaken for
        # a door/zone/output that was actually removed on the controller.
        self.last_cycle_ok_keys: set[str] = set()

    # ---------- Requesting data outside the schedule ----------

    async def async_request_refresh(self) -> None:
        """Refresh everything (the refresh service)."""
        self._request(k for k in self._fetchers() if k != "api_info")
        await super().async_request_refresh()

    @callback
    def async_event_refresh(self, *groups: str) -> None:
        """Refresh what a webhook event can have changed."""
        in_use = set(self.async_contexts())
        self.async_request_keys(
            *(k for g in groups for k in POLL_GROUPS.get(g, ()) if k in in_use),
            delay=_EVENT_DELAY_S,
            spacing=_EVENT_SPACING_S,
        )

    @callback
    def async_confirm_command(self, key: str, item_id: Any = None) -> None:
        """Read back the state a command changes, until the change shows."""
        items, _ = self._confirming.get(key, ({}, ()))
        items[item_id] = _item((self.data or {}).get(_DATA_KEY.get(key, key)), item_id)
        self._confirming[key] = (items, _CONFIRM_DELAYS_S[1:])
        self.async_request_keys(key, delay=_CONFIRM_DELAYS_S[0], spacing=_CONFIRM_SPACING_S)

    @callback
    def async_request_keys(self, *keys: str, delay: float = 0.0, spacing: float = 0.0) -> None:
        """Fetch keys after delay seconds, at least spacing seconds after their last fetch."""
        self._request(keys, delay, spacing)
        self._arm_request_timer()

    def _request(self, keys, delay: float = 0.0, spacing: float = 0.0) -> None:
        now = time.monotonic()
        for key in keys:
            due = max(now + delay, self._fetched_at.get(key, 0.0) + spacing)
            self._due[key] = min(due, self._due.get(key, due))
            self._requested.add(key)

    @callback
    def _arm_request_timer(self) -> None:
        self._cancel_request_timer()
        # While the controller doesn't answer, the scheduled check is the only one trying.
        if self._requested and self._unreachable_since is None and not self._shutdown_requested:
            wait = min(self._due[k] for k in self._requested) - time.monotonic()
            self._request_timer = async_call_later(self.hass, max(0.0, wait), self._async_run_requests)

    @callback
    def _cancel_request_timer(self) -> None:
        if self._request_timer:
            self._request_timer()
            self._request_timer = None

    async def _async_run_requests(self, _now: Any) -> None:
        self._request_timer = None
        await self.async_refresh()

    async def async_shutdown(self) -> None:
        await super().async_shutdown()
        self._cancel_request_timer()

    # ---------- Polling ----------

    def _fetchers(self) -> dict[str, Callable[[], Any]]:
        c = self.client
        list_areas = getattr(c, "list_areas_status", None) or getattr(c, "list_areas", None)
        list_zones = getattr(c, "list_zones_status", None) or getattr(c, "list_zones", None)
        get_io = getattr(c, "get_io_userdefined", None)
        get_api_info = getattr(c, "get_api_info", None)
        list_cardholders = getattr(c, "list_card_holders_filter", None)
        get_gdc = getattr(c, "get_global_door_control", None)
        get_threat = getattr(c, "get_threat_level", None)
        fetchers: dict[str, Callable[[], Any]] = {"doors": c.list_doors}
        if get_io:
            fetchers["io_inputs"] = lambda: get_io(28)
            fetchers["io_outputs"] = lambda: get_io(29)
        if list_areas:
            fetchers["areas"] = list_areas
        if list_zones:
            fetchers["zones"] = list_zones
        if get_gdc:
            fetchers["global_door_control"] = get_gdc
        if get_threat:
            fetchers["threat_level"] = get_threat
        if get_api_info:
            fetchers["api_info"] = get_api_info
        if list_cardholders:
            fetchers["cardholders_meta"] = lambda: list_cardholders({"cardHolderFilter": {"doNotFetchData": True}})
        return fetchers

    def _select_keys(self, fetchers: Mapping[str, Any], now: float) -> list[str]:
        """The keys to fetch on this wake-up, in order."""
        if self.data is None:
            return list(fetchers)
        in_use = set(self.async_contexts())
        if self._unreachable_since is not None:
            # Just check whether it answers again, not always with the same request
            # (which may be the only one that fails).
            keys = [k for k in fetchers if k in in_use or k in self._requested]
            return sorted(keys, key=lambda k: self._fail_count.get(k, 0))[:1]
        due = sorted(
            (
                k
                for k in fetchers
                if (k in in_use or k in self._requested)
                and self._due.get(k, 0.0) <= now + (0.0 if k in self._requested else _DUE_TOLERANCE_S)
            ),
            key=lambda k: self._due.get(k, 0.0),
        )
        if requested := [k for k in due if k in self._requested]:
            return requested
        if _PRIORITY_KEY in due:
            return [_PRIORITY_KEY]
        return due[:1] if now + _DUE_TOLERANCE_S >= self._rest_until else []

    def _record_failure(self, key: str, err: Exception) -> None:
        now = time.monotonic()
        count = self._fail_count.get(key, 0) + 1
        self._fail_count[key] = count
        self._failing_since.setdefault(key, now)
        backoff = _RETRY_BACKOFF_S[min(count, len(_RETRY_BACKOFF_S)) - 1]
        self._due[key] = now + backoff
        # A one-off failure is routine on a busy LAN; only repeated ones are worth a warning.
        log = _LOGGER.warning if count > 1 and self._unreachable_since is None else _LOGGER.debug
        log("TechPoint: %s fetch failed (attempt %s, retrying in %ss): %s", key, count, backoff, err)

    def _record_success(self, key: str, fetched_at: float) -> None:
        self._fail_count.pop(key, None)
        self._failing_since.pop(key, None)
        self._fetched_at[key] = fetched_at
        now = time.monotonic()
        took = now - fetched_at
        if key != _PRIORITY_KEY:
            self._rest_until = now + _REST_FACTOR * took
        if key not in self._requested:  # else asked for again while it was being fetched
            # Counted from when it was due if it was fetched a little early, so waking up
            # early doesn't add requests; and never due again before a pause of its own.
            base = min(max(fetched_at, self._due.get(key, 0.0)), fetched_at + _DUE_TOLERANCE_S)
            self._due[key] = max(base + self._intervals[_KEY_GROUP[key]], now + took)
        self._unreachable_since = None
        if self._outage_shown:
            _LOGGER.info("TechPoint: controller answers again")
            # Everything was cleared: read it all again without waiting out intervals.
            self._outage_shown = False
            self._fail_count.clear()
            self._failing_since.clear()
            self._due = {key: self._due[key]}
            self._requested.clear()

    def _check_confirmation(self, key: str, value: Any) -> None:
        """Read a commanded state again later if it hasn't changed yet."""
        if key not in self._confirming or key in self._requested:
            return
        items, delays = self._confirming.pop(key)
        items = {i: before for i, before in items.items() if _item(value, i) == before}
        if items and delays:
            self._confirming[key] = (items, delays[1:])
            self._request((key,), delay=delays[0])

    def _schedule_next(self, fetchers: Mapping[str, Any]) -> None:
        """Wake up when the next data type is due, instead of on a fixed tick."""
        now = time.monotonic()
        in_use = set(self.async_contexts()) or set(fetchers)  # no entities yet during setup
        waits = [
            max(self._due.get(k, now), 0.0 if k == _PRIORITY_KEY else self._rest_until) - now
            for k in fetchers
            if k in in_use
        ]
        wait = max(_MIN_WAIT_S, min([_MAX_WAIT_S, *waits]))
        if self._unreachable_since is not None:
            wait = _UNREACHABLE_RETRY_S
        self.update_interval = timedelta(seconds=wait)

    async def _async_update_data(self) -> Dict[str, Any]:
        # Older HA releases don't serialize async_refresh with the scheduled refresh.
        async with self._poll_lock:
            return await self._async_poll()

    async def _async_poll(self) -> Dict[str, Any]:
        first_poll = self.data is None
        fetchers = self._fetchers()
        data: Dict[str, Any] = {**_DATA_DEFAULTS, **(self.data or {})}
        ok_keys: set[str] = set()
        last_error: Exception | None = None
        unreachable = 0

        # One request at a time: a command only ever waits for the request in progress.
        for key in self._select_keys(fetchers, time.monotonic()):
            fetch_started = time.monotonic()
            self._requested.discard(key)
            try:
                val = await fetchers[key]()
            except Exception as err:  # noqa: BLE001
                last_error = err
                self._record_failure(key, err)
                if not isinstance(err, ControllerUnreachable):
                    continue
                unreachable += 1
                if not first_poll:
                    # Don't pile the remaining requests onto a controller in trouble.
                    if self._unreachable_since is None:
                        self._unreachable_since = time.monotonic()
                    break
                if key == "doors" or unreachable > 1:
                    ok_keys.clear()
                    break
                _LOGGER.warning(
                    "TechPoint: could not read %s during setup; if entities are missing, "
                    "reload the integration: %s", key, err
                )
                continue
            self._record_success(key, fetch_started)
            ok_keys.add(key)
            data[_DATA_KEY.get(key, key)] = value = _to_data(key, val)
            self._check_confirmation(key, value)

        if first_poll and not ok_keys:
            # Fail the setup, so HA retries it. Entities are created from this data, so
            # going on without any would leave none until the integration is reloaded.
            raise UpdateFailed(f"controller did not answer: {last_error}")

        self._clear_stale(data)
        self.last_cycle_ok_keys = ok_keys
        self._schedule_next(fetchers)
        self._arm_request_timer()
        return data

    def _clear_stale(self, data: Dict[str, Any]) -> None:
        """Clear what has kept failing for too long, so a real outage shows."""
        now = time.monotonic()
        if self._unreachable_since is not None and now - self._unreachable_since >= _STALE_AFTER_S:
            stale = [k for k in _KEY_GROUP if k != "api_info"]
            if not self._outage_shown:
                self._outage_shown = True
                _LOGGER.warning(
                    "TechPoint: controller has not answered for %.0f seconds", now - self._unreachable_since
                )
        else:
            stale = [
                k
                for k, since in self._failing_since.items()
                if now - since >= _STALE_AFTER_S and self._fail_count.get(k, 0) > 1
            ]
        for key in stale:
            data_key = _DATA_KEY.get(key, key)
            data[data_key] = _DATA_DEFAULTS[data_key]

    @callback
    def _async_refresh_finished(self) -> None:
        if self.on_polled and self.last_update_success:
            try:
                self.on_polled()
            except Exception:  # noqa: BLE001
                _LOGGER.exception("TechPoint: error after poll")


class TechPointEntity(CoordinatorEntity[TechPointCoordinator]):
    """Entity showing one data type, which is polled only while such an entity is enabled."""

    def __init__(self, coordinator: TechPointCoordinator, data_key: str) -> None:
        super().__init__(coordinator, context=data_key)
        self._data_key = data_key

    async def async_update(self) -> None:
        """Refresh only this entity's data type (homeassistant.update_entity)."""
        if self.enabled:
            self.coordinator.async_request_keys(self._data_key, spacing=1.0)
