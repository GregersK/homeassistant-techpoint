from __future__ import annotations

from typing import Any

from homeassistant.components.alarm_control_panel import (
    AlarmControlPanelEntity,
    AlarmControlPanelEntityFeature,
    AlarmControlPanelState,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import TechPointCoordinator, TechPointEntity
from .device import make_device_context, build_device_info, entity_name

# TechPoint's intrusion API only offers Set/Unset for an area (no partial set or
# bypass command), so only arm away is advertised. Partial-set/isolated states the
# controller reports are still shown via STATE_MAP.
FEATURES = AlarmControlPanelEntityFeature.ARM_AWAY

# TechPoint state -> HA AlarmControlPanelState
STATE_MAP: dict[int, AlarmControlPanelState] = {
    1: AlarmControlPanelState.DISARMED,           # Unset
    2: AlarmControlPanelState.ARMED_AWAY,          # Set
    3: AlarmControlPanelState.ARMED_HOME,          # Partial set
    4: AlarmControlPanelState.DISARMED,            # Disabled
    5: AlarmControlPanelState.ARMED_CUSTOM_BYPASS, # Isolated
}
# An alarm is reported in stateFlags; state stays "Set" (or "Unset") meanwhile.
_FLAG_ALARM = 2


async def async_setup_entry(
    hass: HomeAssistant,
    entry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    coord: TechPointCoordinator = data["coordinator"]
    entities: list[AlarmControlPanelEntity] = []

    snapshot = coord.data or {}
    for area in [x for x in snapshot.get("areas", []) if x.get("io_type") == 17]:
        entities.append(TechPointAreaAlarm(coord, entry.entry_id, area))

    async_add_entities(entities)


class TechPointAreaAlarm(TechPointEntity, AlarmControlPanelEntity):
    _attr_has_entity_name = True
    _attr_supported_features = FEATURES
    _attr_code_arm_required = False
    _attr_code_disarm_required = False

    def __init__(self, coordinator: TechPointCoordinator, entry_id: str, area: dict[str, Any]) -> None:
        super().__init__(coordinator, "areas")
        self._entry_id = entry_id
        self._area_id = area["id"]
        self._io_id = area["io_id"]
        self._attr_unique_id = f"{entry_id}_area_{self._area_id}"

    def _current(self) -> dict[str, Any] | None:
        snapshot = self.coordinator.data or {}
        for a in snapshot.get("areas", []):
            if a.get("id") == self._area_id:
                return a
        return None

    @property
    def name(self) -> str | None:
        grouping = self.coordinator.hass.data[DOMAIN][self._entry_id].get("device_grouping")
        cur = self._current() or {}
        return entity_name(grouping, cur.get("name"), self._area_id, "Area", primary=True)

    @property
    def device_info(self) -> DeviceInfo:
        grouping = self.coordinator.hass.data[DOMAIN][self._entry_id].get("device_grouping")
        ctx = make_device_context(self.coordinator.hass, self._entry_id, self.coordinator.name)
        area = self._current() or {}
        base = area.get("name") or f"{self._area_id}"
        return build_device_info(ctx, grouping, "area", item_id=self._area_id, item_name=str(base))

    @property
    def alarm_state(self) -> AlarmControlPanelState | None:
        area = self._current() or {}
        if _FLAG_ALARM in (area.get("state_flags") or ()):
            return AlarmControlPanelState.TRIGGERED
        try:
            return STATE_MAP.get(int(area.get("state", 0)))
        except Exception:  # noqa: BLE001
            return None

    async def async_alarm_disarm(self, code: str | None = None) -> None:
        # TechPoint: command 2 = Unset (disarm)
        client = self.coordinator.hass.data[DOMAIN][self._entry_id]["client"]
        await client.intrusion_command([self._io_id], 2)
        self.coordinator.async_confirm_command("areas", self._area_id)

    async def async_alarm_arm_away(self, code: str | None = None) -> None:
        # TechPoint: command 3 = Set (arm)
        client = self.coordinator.hass.data[DOMAIN][self._entry_id]["client"]
        await client.intrusion_command([self._io_id], 3)
        self.coordinator.async_confirm_command("areas", self._area_id)

    @property
    def extra_state_attributes(self):
        area = self._current() or {}
        return {
            "area_id": self._area_id,
            "io_id": self._io_id,
            "raw": area.get("raw"),
        }
