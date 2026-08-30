"""Tests for weather-aware twilight estimation."""

from unittest import TestCase

from custom_components.drone_met.twilight import estimate_outdoor_illuminance


class TwilightTests(TestCase):
    """Check monotonic light and cloud behavior."""

    def test_light_falls_through_twilight(self) -> None:
        horizon = estimate_outdoor_illuminance(0, 0)
        civil_end = estimate_outdoor_illuminance(-6, 0)
        nautical_end = estimate_outdoor_illuminance(-12, 0)
        night = estimate_outdoor_illuminance(-13, 0)
        self.assertGreater(horizon, civil_end)
        self.assertGreater(civil_end, nautical_end)
        self.assertEqual(night, 0)

    def test_clouds_reduce_estimated_lux(self) -> None:
        clear = estimate_outdoor_illuminance(15, 0)
        overcast = estimate_outdoor_illuminance(15, 100)
        self.assertGreater(clear, overcast)
        self.assertGreater(overcast, 0)

    def test_cloud_cover_is_clamped(self) -> None:
        self.assertEqual(
            estimate_outdoor_illuminance(10, -20),
            estimate_outdoor_illuminance(10, 0),
        )
        self.assertEqual(
            estimate_outdoor_illuminance(10, 120),
            estimate_outdoor_illuminance(10, 100),
        )
