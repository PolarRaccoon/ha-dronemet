"""Shared entity helpers for DroneMet."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import DroneMetConfigEntry
from .const import CONF_CUSTOM_DRONE_NAME, CONF_LOCATION_NAME, DOMAIN, NAME
from .coordinator import DroneMetCoordinator
from .models import DRONE_CUSTOM, get_profile


class DroneMetEntity(CoordinatorEntity[DroneMetCoordinator]):
    """Base entity for a DroneMet location."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: DroneMetCoordinator,
        entry: DroneMetConfigEntry,
        unique_key: str,
    ) -> None:
        super().__init__(coordinator)
        self.entry = entry
        self._attr_unique_id = f"{entry.entry_id}_{unique_key}"

    @property
    def device_info(self) -> DeviceInfo:
        """Return the virtual flight-location device."""
        config = self.coordinator.config
        profile = get_profile(config)
        model_name = (
            config.get(CONF_CUSTOM_DRONE_NAME, profile.name)
            if profile.key == DRONE_CUSTOM
            else profile.name
        )
        location = config.get(CONF_LOCATION_NAME, "Home")
        return DeviceInfo(
            identifiers={(DOMAIN, self.entry.entry_id)},
            name=f"{NAME} — {location}",
            manufacturer=NAME,
            model=f"Flight conditions for {model_name}",
        )
