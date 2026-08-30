"""Binary sensor platform for DroneMet."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import DroneMetConfigEntry
from .const import SCORE_BAD, SCORE_CAUTION, SCORE_GOOD
from .entity import DroneMetEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DroneMetConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the flight-condition problem sensor."""
    async_add_entities(
        [FlightConditionsProblemBinarySensor(entry.runtime_data.coordinator, entry)]
    )


class FlightConditionsProblemBinarySensor(DroneMetEntity, BinarySensorEntity):
    """On means at least one required condition needs attention."""

    _attr_translation_key = "flight_conditions_problem"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_icon = "mdi:drone"

    def __init__(self, coordinator, entry: DroneMetConfigEntry) -> None:
        super().__init__(coordinator, entry, "flight_conditions_problem")

    @property
    def is_on(self) -> bool | None:
        overall = self.coordinator.data.overall
        if overall == SCORE_GOOD:
            return False
        if overall in {SCORE_CAUTION, SCORE_BAD}:
            return True
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        return {
            "overall": data.overall,
            "issues": {
                key: value for key, value in data.scores.items() if value != SCORE_GOOD
            },
            "retrieved_at": data.retrieved_at,
        }
