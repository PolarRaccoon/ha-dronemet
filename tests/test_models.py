"""Tests for drone profiles and limit validation."""

from dataclasses import replace
from unittest import TestCase

from custom_components.drone_met.models import (
    DEFAULT_DRONE_MODEL,
    DRONE_PROFILES,
    MINI_4_PRO_THRESHOLDS,
    validate_thresholds,
)


class ModelTests(TestCase):
    """Verify documented manufacturer data and configurable limits."""

    def test_mini_4_pro_profile(self) -> None:
        profile = DRONE_PROFILES[DEFAULT_DRONE_MODEL]
        self.assertEqual(profile.name, "DJI Mini 4 Pro")
        self.assertEqual(profile.official_max_wind_ms, 10.7)
        self.assertEqual(profile.official_temperature_min_c, -10)
        self.assertEqual(profile.official_temperature_max_c, 40)

    def test_default_limits_are_consistent(self) -> None:
        self.assertTrue(validate_thresholds(MINI_4_PRO_THRESHOLDS))

    def test_rejects_inverted_limits(self) -> None:
        invalid = replace(
            MINI_4_PRO_THRESHOLDS,
            wind_good_max=12,
            wind_hard_max=10,
        )
        self.assertFalse(validate_thresholds(invalid))

    def test_rejects_invalid_flight_altitude(self) -> None:
        invalid = replace(MINI_4_PRO_THRESHOLDS, flight_altitude_max=0)
        self.assertFalse(validate_thresholds(invalid))
