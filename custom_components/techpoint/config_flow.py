from __future__ import annotations

import re
from typing import Any, Dict
from urllib.parse import urlparse

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import HomeAssistant

from .const import (
    CONF_AUTH_TYPE,
    CONF_BASE_URL,
    CONF_DEVICE_ID,
    CONF_LAN_PASSWORD,
    CONF_LAN_TOKEN,
    CONF_LAN_USERNAME,
    CONF_MODE,
    CONF_NAME,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
    POLL_INTERVAL_OPTIONS,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    DEFAULT_AUTH_TYPE,
    DEFAULT_NAME,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_VERIFY_SSL_CLOUD,
    DEFAULT_VERIFY_SSL_LAN,
    CONF_DEVICE_GROUPING,
    DEVICE_GROUPINGS,
    DEFAULT_DEVICE_GROUPING,
    CONF_EVENTS_DOOR,
    CONF_EVENTS_ALARM,
    CONF_EVENTS_TAMPER,
    CONF_EVENTS_ERROR,
    DOMAIN,
    MODE_CLOUD,
    MODE_LAN,
    MODES,
    CONF_EVENT_LOG_MAX,
    DEFAULT_EVENT_LOG_MAX,
)
from .webhook import get_webhook_url
from .api.factory import create_client
from .discovery import DiscoveredController, async_discover_controllers
from .util import known_system_members

_MANUAL = "manual"


def _ensure_scheme(url: str, default_scheme: str = "https") -> str:
    u = (url or "").strip()
    if not u:
        return u
    if re.match(r"^https?://", u, re.I):
        return u
    return f"{default_scheme}://{u}"


def _normalize_lan_input(host_or_url: str) -> str:
    # factory will append /api/v1; we only ensure scheme for unique id
    return _ensure_scheme(host_or_url).rstrip("/")


def _normalize_cloud_input(url: str) -> str:
    u = _ensure_scheme(url).rstrip("/")
    low = u.lower()
    for suffix in ("/api/v1", "/api"):
        if low.endswith(suffix):
            u = u[: -len(suffix)]
            break
    return u.rstrip("/")


def _is_auth_error(err: Exception) -> bool:
    s = str(err)
    return (" 401" in s) or ("Unauthorized" in s) or ("auth" in s.lower())


async def _probe(hass: HomeAssistant, base_url: str, data: Dict[str, Any]) -> None:
    client = create_client(hass, base_url, data)
    # Prefer fast /info/api probe
    if hasattr(client, "get_api_info"):
        await client.get_api_info()
    else:
        await client.list_doors()


async def _master_if_slave(hass: HomeAssistant, base_url: str, data: Dict[str, Any]) -> Dict[str, Any] | None:
    """Return the master's /techpoints record if base_url is a slave, else None."""
    client = create_client(hass, base_url, data)
    if not hasattr(client, "list_techpoints"):
        return None
    try:
        techpoints = await client.list_techpoints()
    except Exception:  # noqa: BLE001
        return None
    host = urlparse(_ensure_scheme(base_url)).hostname
    this = next((tp for tp in techpoints if str(tp.get("ipAddress") or "").strip() == host), None)
    if this is None or this.get("isMaster") is not False:
        return None
    return next((tp for tp in techpoints if tp.get("isMaster") is True), {})


def _controller_label(controller: DiscoveredController) -> str:
    label = f"{controller.name or 'TechPoint'} ({controller.host})"
    if controller.version:
        label += f", v{controller.version}"
    return label


class TechPointConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._discovered: Dict[str, DiscoveredController] = {}
        self._host: str | None = None
        self._host_name: str | None = None

    def _configured_hosts(self) -> set[str]:
        hosts: set[str] = set()
        for entry in self._async_current_entries(include_ignore=False):
            url = entry.data.get(CONF_BASE_URL)
            if url and (host := urlparse(_ensure_scheme(url)).hostname):
                hosts.add(host)
        return hosts

    @staticmethod
    def async_get_options_flow(config_entry: config_entries.ConfigEntry) -> "TechPointOptionsFlowHandler":
        return TechPointOptionsFlowHandler(config_entry)

    async def async_step_user(self, user_input: Dict[str, Any] | None = None):
        if user_input is None:
            return self.async_show_form(
                step_id="user",
                data_schema=vol.Schema({
                    vol.Required(CONF_MODE, default=MODE_LAN): vol.In(MODES)
                }),
            )

        mode = user_input[CONF_MODE]
        if mode == MODE_CLOUD:
            return await self.async_step_cloud()
        return await self.async_step_lan_search()

    async def async_step_lan_search(self, user_input: Dict[str, Any] | None = None):
        """Search the LAN and let the user pick a controller, or fall back to manual entry."""
        configured = self._configured_hosts() | known_system_members(self.hass)
        self._discovered = {
            c.host: c
            for c in await async_discover_controllers(self.hass)
            if c.host not in configured and c.mac not in configured
        }
        if not self._discovered:
            return await self.async_step_lan()
        return await self.async_step_pick_controller()

    async def async_step_pick_controller(self, user_input: Dict[str, Any] | None = None):
        if user_input is not None:
            choice = user_input["controller"]
            if choice != _MANUAL and choice in self._discovered:
                self._host = choice
                self._host_name = self._discovered[choice].name
            return await self.async_step_lan()

        options = {host: _controller_label(c) for host, c in self._discovered.items()}
        options[_MANUAL] = "Enter address manually"
        return self.async_show_form(
            step_id="pick_controller",
            data_schema=vol.Schema({vol.Required("controller"): vol.In(options)}),
        )

    async def async_step_integration_discovery(self, discovery_info: Dict[str, Any]):
        """A controller answered the background LAN search."""
        host = discovery_info["host"]
        await self.async_set_unique_id(f"{MODE_LAN}:{_normalize_lan_input(host)}")
        self._abort_if_unique_id_configured()
        # Entries set up with a hostname or port have a different unique id, and
        # slaves are reached through their master's entry.
        members = self._configured_hosts() | known_system_members(self.hass)
        if host in members or discovery_info.get("mac") in members:
            return self.async_abort(reason="already_configured")

        self._host = host
        self._host_name = discovery_info.get("name")
        self.context["title_placeholders"] = {"name": self._host_name or host}
        return await self.async_step_discovery_confirm()

    async def async_step_discovery_confirm(self, user_input: Dict[str, Any] | None = None):
        if user_input is not None:
            return await self.async_step_lan()
        return self.async_show_form(
            step_id="discovery_confirm",
            description_placeholders={"name": self._host_name or "TechPoint", "host": self._host or ""},
        )

    async def async_step_lan(self, user_input: Dict[str, Any] | None = None):
        errors: Dict[str, str] = {}
        placeholders: Dict[str, str] = {}
        username = vol.UNDEFINED

        if user_input is not None:
            base_url_raw = user_input[CONF_BASE_URL]
            unique_base = _normalize_lan_input(base_url_raw)
            unique_id = f"{MODE_LAN}:{unique_base}"
            # Don't refuse because a "Discovered" card for the same controller is
            # pending: HA removes that card once this entry is created.
            await self.async_set_unique_id(unique_id, raise_on_progress=False)
            self._abort_if_unique_id_configured()

            data = dict(user_input)
            data[CONF_MODE] = MODE_LAN

            try:
                await _probe(self.hass, base_url_raw, data)
            except Exception as err:  # noqa: BLE001
                errors["base"] = "auth" if _is_auth_error(err) else "cannot_connect"
            else:
                master = await _master_if_slave(self.hass, base_url_raw, data)
                if master is None:
                    title = data.get(CONF_NAME) or DEFAULT_NAME
                    return self.async_create_entry(title=title, data=data)
                # Only the master may be added: it covers the whole system and its
                # slaves are reached through it. Point the form at the master instead.
                errors["base"] = "is_slave" if master.get("ipAddress") else "is_slave_unknown_master"
                placeholders = {
                    "name": data.get(CONF_NAME) if data.get(CONF_NAME) not in (None, "", DEFAULT_NAME) else base_url_raw,
                    "master": master.get("name") or master.get("ipAddress") or "?",
                    "master_host": master.get("ipAddress") or "?",
                }
                if master.get("ipAddress"):
                    self._host = master["ipAddress"]
                    self._host_name = master.get("name") or self._host_name
                username = user_input.get(CONF_LAN_USERNAME) or vol.UNDEFINED

        schema = vol.Schema({
            vol.Required(CONF_BASE_URL, default=self._host or vol.UNDEFINED): str,
            vol.Optional(CONF_NAME, default=self._host_name or DEFAULT_NAME): str,
            vol.Optional(CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL): vol.Coerce(int),
            vol.Optional(CONF_VERIFY_SSL, default=DEFAULT_VERIFY_SSL_LAN): bool,
            vol.Optional(CONF_LAN_USERNAME, default=username): str,
            vol.Optional(CONF_LAN_PASSWORD): str,
            vol.Optional(CONF_LAN_TOKEN): str,
        })

        return self.async_show_form(
            step_id="lan", data_schema=schema, errors=errors, description_placeholders=placeholders
        )

    async def async_step_cloud(self, user_input: Dict[str, Any] | None = None):
        errors: Dict[str, str] = {}

        if user_input is not None:
            cloud_root = _normalize_cloud_input(user_input[CONF_BASE_URL])
            device_id = str(user_input.get(CONF_DEVICE_ID) or "").strip()
            unique_id = f"{MODE_CLOUD}:{cloud_root}:{device_id}"
            await self.async_set_unique_id(unique_id)
            self._abort_if_unique_id_configured()

            data = dict(user_input)
            data[CONF_MODE] = MODE_CLOUD
            data[CONF_BASE_URL] = cloud_root

            try:
                await _probe(self.hass, cloud_root, data)
            except Exception as err:  # noqa: BLE001
                errors["base"] = "auth" if _is_auth_error(err) else "cannot_connect"
            else:
                title = data.get(CONF_NAME) or DEFAULT_NAME
                return self.async_create_entry(title=title, data=data)

        schema = vol.Schema({
            vol.Required(CONF_BASE_URL): str,
            vol.Required(CONF_DEVICE_ID): str,
            vol.Required(CONF_USERNAME): str,
            vol.Required(CONF_PASSWORD): str,
            vol.Optional(CONF_AUTH_TYPE, default=DEFAULT_AUTH_TYPE): vol.Coerce(int),
            vol.Optional(CONF_NAME, default=DEFAULT_NAME): str,
            vol.Optional(CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL): vol.Coerce(int),
            vol.Optional(CONF_VERIFY_SSL, default=DEFAULT_VERIFY_SSL_CLOUD): bool,
        })

        return self.async_show_form(step_id="cloud", data_schema=schema, errors=errors)


class TechPointOptionsFlowHandler(config_entries.OptionsFlow):
    """Handle TechPoint options."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._config_entry = config_entry

    async def async_step_init(self, user_input: Dict[str, Any] | None = None):
        errors: Dict[str, str] = {}

        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        cur = {**self._config_entry.data, **(self._config_entry.options or {})}

        is_lan = cur.get(CONF_MODE) == MODE_LAN

        schema = vol.Schema({
            **{
                vol.Optional(key, default=cur.get(key, default)): vol.All(vol.Coerce(int), vol.Range(min=1))
                for key, default in POLL_INTERVAL_OPTIONS.values()
            },
            vol.Optional(CONF_VERIFY_SSL, default=cur.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL_LAN if is_lan else DEFAULT_VERIFY_SSL_CLOUD)): bool,
            vol.Optional(CONF_DEVICE_GROUPING, default=cur.get(CONF_DEVICE_GROUPING, DEFAULT_DEVICE_GROUPING)): vol.In(DEVICE_GROUPINGS),
            # Realtime events (LAN only). Default True for LAN so webhook is registered automatically.
            vol.Optional(CONF_EVENTS_DOOR, default=cur.get(CONF_EVENTS_DOOR, is_lan)): bool,
            vol.Optional(CONF_EVENTS_ALARM, default=cur.get(CONF_EVENTS_ALARM, is_lan)): bool,
            vol.Optional(CONF_EVENTS_TAMPER, default=cur.get(CONF_EVENTS_TAMPER, is_lan)): bool,
            vol.Optional(CONF_EVENTS_ERROR, default=cur.get(CONF_EVENTS_ERROR, is_lan)): bool,
            vol.Optional(CONF_EVENT_LOG_MAX, default=cur.get(CONF_EVENT_LOG_MAX, DEFAULT_EVENT_LOG_MAX)): vol.Coerce(int),
        })

        webhook_url = get_webhook_url(self.hass, self._config_entry.entry_id)

        return self.async_show_form(
            step_id="init",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "webhook_url": webhook_url,
                "tp_endpoint": "/events/webhook",
                "auth_type": "None",
            },
        )
