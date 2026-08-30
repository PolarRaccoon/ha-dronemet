"""Regression tests for Home Assistant coordinator behavior."""

import asyncio
from unittest import TestCase, mock, skipUnless

try:
    import homeassistant.helpers.update_coordinator  # noqa: F401
except ModuleNotFoundError:
    HAS_HOME_ASSISTANT = False
else:
    HAS_HOME_ASSISTANT = True


@skipUnless(HAS_HOME_ASSISTANT, "requires a Home Assistant test environment")
class CoordinatorTests(TestCase):
    """Verify local recalculation does not interfere with provider polling."""

    def test_derived_refresh_does_not_reset_provider_interval(self) -> None:
        """Notify entities without calling the timer-resetting coordinator API."""
        from custom_components.drone_met.coordinator import DroneMetCoordinator
        from custom_components.drone_met.models import FlightData

        coordinator = object.__new__(DroneMetCoordinator)
        provider_data = FlightData(temperature=10.0)
        derived_data = FlightData(temperature=11.0)
        coordinator._provider_data = provider_data
        coordinator._build_current_data = mock.Mock(return_value=derived_data)
        coordinator.async_set_updated_data = mock.Mock(
            side_effect=AssertionError("derived refresh reset the provider timer")
        )
        coordinator.async_update_listeners = mock.Mock()

        asyncio.run(coordinator.async_refresh_derived_data())

        self.assertIs(coordinator.data, derived_data)
        coordinator._build_current_data.assert_called_once_with(provider_data)
        coordinator.async_set_updated_data.assert_not_called()
        coordinator.async_update_listeners.assert_called_once_with()

    def test_dmi_cloud_fields_and_units(self) -> None:
        """Parse DMI cloud base in metres and visibility in kilometres."""
        from custom_components.drone_met.coordinator import DroneMetCoordinator

        class Response:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return False

            def raise_for_status(self):
                return None

            async def json(self):
                return {
                    "current": {
                        "time": "2026-08-30T12:00:00Z",
                        "temperature_2m": 17,
                        "precipitation": 0,
                        "wind_speed_10m": 3,
                        "wind_speed_100m": 5,
                        "wind_gusts_10m": 7,
                        "wind_direction_10m": 215,
                        "visibility": 23600,
                        "cloud_cover": 100,
                        "cloud_cover_low": 80,
                        "cloud_cover_2m": 10,
                        "cloud_base": 450,
                        "weather_code": 3,
                    }
                }

        session = mock.Mock()
        session.get.return_value = Response()
        coordinator = object.__new__(DroneMetCoordinator)
        coordinator._lat = 54.5
        coordinator._lon = 9.5
        coordinator._session = session
        coordinator.config = {}

        data = asyncio.run(coordinator._fetch_dmi())

        self.assertEqual(data.visibility, 23.6)
        self.assertEqual(data.low_cloud_cover, 80)
        self.assertEqual(data.fog_cover, 10)
        self.assertEqual(data.cloud_base, 450)
        self.assertEqual(data.wind_speed, 5)
        self.assertEqual(data.sources["cloud_base"], "DMI HARMONIE via Open-Meteo")

    def test_wind_above_flight_ceiling_is_context_only(self) -> None:
        from custom_components.drone_met.coordinator import DroneMetCoordinator

        coordinator = object.__new__(DroneMetCoordinator)
        coordinator.config = {"flight_altitude_max": 100}

        result = coordinator._wind_for_flight_ceiling(
            {"10m": 3, "50m": 5, "100m": 7, "150m": 12}
        )

        self.assertEqual(result, ("100m", 7))

    def test_zero_cloud_base_is_a_no_cloud_sentinel(self) -> None:
        from custom_components.drone_met.coordinator import _cloud_base_to_m

        self.assertIsNone(_cloud_base_to_m(0))
        self.assertEqual(_cloud_base_to_m(620), 620)
