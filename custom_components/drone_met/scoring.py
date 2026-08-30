"""Pure condition scoring for DroneMet."""

from __future__ import annotations

from collections.abc import Iterable

from .const import (
    CONDITION_CLOUD_CLEARANCE,
    CONDITION_DAYLIGHT,
    CONDITION_GUSTS,
    CONDITION_KP,
    CONDITION_PRECIPITATION,
    CONDITION_SATELLITES,
    CONDITION_TEMPERATURE,
    CONDITION_VISIBILITY,
    CONDITION_WIND,
    SCORE_BAD,
    SCORE_CAUTION,
    SCORE_GOOD,
    SCORE_UNKNOWN,
)
from .models import FlightData, FlightThresholds


def _high_is_bad(value: float | None, good_max: float, hard_max: float) -> str:
    if value is None:
        return SCORE_UNKNOWN
    if value <= good_max:
        return SCORE_GOOD
    if value <= hard_max:
        return SCORE_CAUTION
    return SCORE_BAD


def _high_is_good(value: float | None, good_min: float, hard_min: float) -> str:
    if value is None:
        return SCORE_UNKNOWN
    if value >= good_min:
        return SCORE_GOOD
    if value >= hard_min:
        return SCORE_CAUTION
    return SCORE_BAD


def _temperature(value: float | None, thresholds: FlightThresholds) -> str:
    if value is None:
        return SCORE_UNKNOWN
    if thresholds.temperature_good_min <= value <= thresholds.temperature_good_max:
        return SCORE_GOOD
    if thresholds.temperature_hard_min <= value <= thresholds.temperature_hard_max:
        return SCORE_CAUTION
    return SCORE_BAD


def _precipitation(data: FlightData, thresholds: FlightThresholds) -> str:
    if data.precipitation_active is True:
        return SCORE_BAD
    if data.precipitation_amount is not None and data.precipitation_amount > 0:
        return SCORE_BAD
    probability = data.precipitation_probability
    if probability is None:
        return SCORE_UNKNOWN
    if probability <= thresholds.precipitation_probability_good_max:
        return SCORE_GOOD
    if probability <= thresholds.precipitation_probability_caution_max:
        return SCORE_CAUTION
    return SCORE_BAD


def _kp(value: float | None, thresholds: FlightThresholds) -> str:
    if value is None:
        return SCORE_UNKNOWN
    if value >= thresholds.kp_bad_min:
        return SCORE_BAD
    if value >= thresholds.kp_caution_min:
        return SCORE_CAUTION
    return SCORE_GOOD


def _cloud_clearance(data: FlightData, thresholds: FlightThresholds) -> str:
    """Score estimated cloud base against the configured flight ceiling."""
    value = data.cloud_base
    if value is None or value <= 0:
        # DMI uses 0 m as a no-cloud-base sentinel when low cloud cover is 0%.
        if data.low_cloud_cover is not None and data.low_cloud_cover <= 0:
            return SCORE_GOOD
        return SCORE_UNKNOWN
    if value <= thresholds.flight_altitude_max:
        return SCORE_BAD
    if value <= (thresholds.flight_altitude_max + thresholds.cloud_clearance_buffer):
        return SCORE_CAUTION
    return SCORE_GOOD


def evaluate_conditions(
    data: FlightData, thresholds: FlightThresholds
) -> dict[str, str]:
    """Evaluate every supported condition once."""
    scores = {
        CONDITION_WIND: _high_is_bad(
            data.wind_speed, thresholds.wind_good_max, thresholds.wind_hard_max
        ),
        CONDITION_GUSTS: _high_is_bad(
            data.gust_speed, thresholds.gust_good_max, thresholds.gust_hard_max
        ),
        CONDITION_PRECIPITATION: _precipitation(data, thresholds),
        CONDITION_TEMPERATURE: _temperature(data.temperature, thresholds),
        CONDITION_VISIBILITY: _high_is_good(
            data.visibility,
            thresholds.visibility_good_min,
            thresholds.visibility_hard_min,
        ),
        CONDITION_DAYLIGHT: _high_is_good(
            data.illuminance,
            thresholds.daylight_good_lux,
            thresholds.daylight_caution_lux,
        ),
        CONDITION_KP: _kp(data.kp_index, thresholds),
        CONDITION_CLOUD_CLEARANCE: _cloud_clearance(data, thresholds),
    }
    if data.satellite_count is not None:
        scores[CONDITION_SATELLITES] = _high_is_good(
            data.satellite_count,
            thresholds.satellites_good_min,
            thresholds.satellites_caution_min,
        )
    return scores


def overall_condition(scores: dict[str, str], required: Iterable[str]) -> str:
    """Return the worst actionable state across required conditions."""
    required_scores = [scores.get(key, SCORE_UNKNOWN) for key in required]
    if any(score == SCORE_BAD for score in required_scores):
        return SCORE_BAD
    if any(score == SCORE_CAUTION for score in required_scores):
        return SCORE_CAUTION
    if any(score == SCORE_UNKNOWN for score in required_scores):
        return SCORE_UNKNOWN
    return SCORE_GOOD
