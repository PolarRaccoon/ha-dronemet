"""Data coordinator for DroneMet."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import aiohttp
from astral import Observer
from astral.sun import elevation as astral_elevation
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    CONDITION_CLOUD_CLEARANCE,
    CONDITION_DAYLIGHT,
    CONDITION_KP,
    CONDITION_SATELLITES,
    CONF_CLOUD_CLEARANCE_REQUIRED,
    CONF_DAYLIGHT_REQUIRED,
    CONF_KP_REQUIRED,
    CONF_LATITUDE,
    CONF_LOCAL_CLOUD_BASE_ENTITY,
    CONF_LOCAL_CLOUD_COVER_ENTITY,
    CONF_LOCAL_GUST_ENTITY,
    CONF_LOCAL_ILLUMINANCE_ENTITY,
    CONF_LOCAL_LOW_CLOUD_COVER_ENTITY,
    CONF_LOCAL_PRECIPITATION_ENTITY,
    CONF_LOCAL_PRECIPITATION_PROBABILITY_ENTITY,
    CONF_LOCAL_SATELLITE_ENTITY,
    CONF_LOCAL_TEMPERATURE_ENTITY,
    CONF_LOCAL_VISIBILITY_ENTITY,
    CONF_LOCAL_WIND_ENTITY,
    CONF_LONGITUDE,
    CONF_SATELLITES_REQUIRED,
    CONF_WEATHER_ENTITY,
    CONF_WEATHER_PROVIDER,
    CORE_CONDITIONS,
    DEFAULT_CLOUD_CLEARANCE_REQUIRED,
    DEFAULT_DAYLIGHT_REQUIRED,
    DEFAULT_KP_REQUIRED,
    DEFAULT_PROVIDER,
    DEFAULT_SATELLITES_REQUIRED,
    DOMAIN,
    KP_NOAA_1M_URL,
    KP_NOAA_3H_URL,
    METNO_API_URL,
    METNO_USER_AGENT,
    OPENMETEO_API_URL,
    PRECIPITATING_WEATHER_STATES,
    PROVIDER_DMI,
    PROVIDER_METNO,
    PROVIDER_NONE,
    PROVIDER_OPENMETEO,
    UPDATE_INTERVAL,
)
from .models import FlightData, get_thresholds
from .scoring import evaluate_conditions, overall_condition
from .twilight import estimate_outdoor_illuminance

_LOGGER = logging.getLogger(__name__)

_WEATHER_FIELDS = (
    "wind_speed",
    "gust_speed",
    "wind_direction",
    "temperature",
    "precipitation_active",
    "precipitation_amount",
    "precipitation_probability",
    "visibility",
    "cloud_cover",
    "low_cloud_cover",
    "fog_cover",
    "cloud_base",
)


def _as_float(value: Any) -> float | None:
    """Return a finite float or None."""
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    if result != result or result in (float("inf"), float("-inf")):
        return None
    return result


def _parse_datetime(value: Any) -> datetime | None:
    """Parse an API timestamp as an aware datetime."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _speed_to_ms(value: float, unit: str | None) -> float | None:
    normalized = (unit or "m/s").strip().lower()
    factors = {
        "m/s": 1.0,
        "km/h": 1.0 / 3.6,
        "kmh": 1.0 / 3.6,
        "mph": 0.44704,
        "kn": 0.514444,
        "kt": 0.514444,
        "kts": 0.514444,
    }
    factor = factors.get(normalized)
    return value * factor if factor is not None else None


def _temperature_to_c(value: float, unit: str | None) -> float | None:
    normalized = (unit or "°c").strip().lower()
    if normalized in {"°c", "c", "celsius"}:
        return value
    if normalized in {"°f", "f", "fahrenheit"}:
        return (value - 32.0) * 5.0 / 9.0
    if normalized in {"k", "kelvin"}:
        return value - 273.15
    return None


def _distance_to_km(value: float, unit: str | None) -> float | None:
    normalized = (unit or "km").strip().lower()
    factors = {
        "km": 1.0,
        "m": 0.001,
        "mi": 1.609344,
        "mile": 1.609344,
        "miles": 1.609344,
        "nmi": 1.852,
    }
    factor = factors.get(normalized)
    return value * factor if factor is not None else None


def _distance_to_m(value: float, unit: str | None) -> float | None:
    normalized = (unit or "m").strip().lower()
    factors = {
        "m": 1.0,
        "meter": 1.0,
        "meters": 1.0,
        "km": 1000.0,
        "ft": 0.3048,
        "feet": 0.3048,
    }
    factor = factors.get(normalized)
    return value * factor if factor is not None else None


def _cloud_base_to_m(value: Any) -> float | None:
    """Normalize provider cloud-base values and no-cloud sentinels."""
    result = _as_float(value)
    return result if result is not None and result > 0 else None


class DroneMetCoordinator(DataUpdateCoordinator[FlightData]):
    """Fetch cloud inputs, merge local entities and evaluate conditions."""

    def __init__(self, hass: HomeAssistant, config: dict[str, Any]) -> None:
        super().__init__(
            hass,
            logger=_LOGGER,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.config = config
        self._lat = float(config.get(CONF_LATITUDE, hass.config.latitude))
        self._lon = float(config.get(CONF_LONGITUDE, hass.config.longitude))
        self._provider = config.get(CONF_WEATHER_PROVIDER, DEFAULT_PROVIDER)
        self._session = async_get_clientsession(hass)
        self._provider_data: FlightData | None = None

    async def _async_update_data(self) -> FlightData:
        weather_result, kp_result = await asyncio.gather(
            self._fetch_weather(),
            self._fetch_kp(),
        )

        provider_data = weather_result.copy()
        provider_data.kp_index = kp_result[0]
        provider_data.kp_observed_at = kp_result[1]
        provider_data.errors.update(kp_result[2])
        if kp_result[0] is not None:
            provider_data.sources["kp_index"] = "NOAA SWPC"
            if kp_result[1] is not None:
                provider_data.source_updated_at["kp_index"] = kp_result[1]
        provider_data.retrieved_at = datetime.now(UTC)
        self._provider_data = provider_data.copy()
        return self._build_current_data(provider_data)

    async def async_refresh_derived_data(self) -> None:
        """Re-read local entities and twilight without delaying cloud polling."""
        if self._provider_data is None:
            return
        # async_set_updated_data() resets DataUpdateCoordinator's refresh interval.
        # This method runs every minute, so using it here would perpetually postpone
        # the 15-minute provider poll. Replace the derived snapshot and notify
        # entities directly, leaving the provider refresh timer untouched.
        self.data = self._build_current_data(self._provider_data)
        self.async_update_listeners()

    def _build_current_data(self, provider_data: FlightData) -> FlightData:
        data = provider_data.copy()
        self._apply_weather_entity(data)
        self._apply_direct_local_entities(data)
        self._apply_twilight(data)

        thresholds = get_thresholds(self.config)
        data.scores = evaluate_conditions(data, thresholds)
        cloud_clearance_required = self.config.get(
            CONF_CLOUD_CLEARANCE_REQUIRED, DEFAULT_CLOUD_CLEARANCE_REQUIRED
        )
        cloud_clearance_enabled = bool(
            self.config.get(CONF_LOCAL_CLOUD_BASE_ENTITY)
            or cloud_clearance_required
            or self._provider == PROVIDER_DMI
        )
        if not cloud_clearance_enabled:
            data.scores.pop(CONDITION_CLOUD_CLEARANCE, None)
        required = list(CORE_CONDITIONS)
        if not self.config.get(CONF_DAYLIGHT_REQUIRED, DEFAULT_DAYLIGHT_REQUIRED):
            required.remove(CONDITION_DAYLIGHT)
        if self.config.get(CONF_KP_REQUIRED, DEFAULT_KP_REQUIRED):
            required.append(CONDITION_KP)
        if self.config.get(CONF_SATELLITES_REQUIRED, DEFAULT_SATELLITES_REQUIRED):
            required.append(CONDITION_SATELLITES)
        if cloud_clearance_required:
            required.append(CONDITION_CLOUD_CLEARANCE)
        data.overall = overall_condition(data.scores, required)
        return data

    async def _fetch_weather(self) -> FlightData:
        if self._provider == PROVIDER_NONE:
            return FlightData()

        if self._provider == PROVIDER_OPENMETEO:
            return await self._safe_weather_fetch(
                PROVIDER_OPENMETEO, self._fetch_openmeteo
            )

        if self._provider == PROVIDER_METNO:
            # Open-Meteo fills fields MET compact does not reliably provide,
            # especially visibility and precipitation probability in some regions.
            metno, openmeteo = await asyncio.gather(
                self._safe_weather_fetch(PROVIDER_METNO, self._fetch_metno),
                self._safe_weather_fetch(PROVIDER_OPENMETEO, self._fetch_openmeteo),
            )
            return self._merge_weather(metno, openmeteo)

        if self._provider == PROVIDER_DMI:
            # DMI HARMONIE supplies low-level cloud, fog and cloud-base fields;
            # the general Open-Meteo model fills any field unavailable at the
            # configured point or beyond DMI's regional/time coverage.
            dmi, openmeteo = await asyncio.gather(
                self._safe_weather_fetch(PROVIDER_DMI, self._fetch_dmi),
                self._safe_weather_fetch(PROVIDER_OPENMETEO, self._fetch_openmeteo),
            )
            return self._merge_weather(dmi, openmeteo)

        return FlightData(errors={"weather": f"Unknown provider: {self._provider}"})

    async def _safe_weather_fetch(
        self,
        provider: str,
        fetcher: Callable[[], Awaitable[FlightData]],
    ) -> FlightData:
        try:
            return await fetcher()
        except TimeoutError:
            return FlightData(errors={provider: "Request timed out"})
        except (aiohttp.ClientError, KeyError, TypeError, ValueError) as err:
            _LOGGER.debug("%s weather fetch failed: %s", provider, err)
            return FlightData(errors={provider: type(err).__name__})

    def _merge_weather(self, primary: FlightData, fallback: FlightData) -> FlightData:
        merged = primary.copy()
        for field_name in _WEATHER_FIELDS:
            if getattr(merged, field_name) is None:
                value = getattr(fallback, field_name)
                if value is not None:
                    setattr(merged, field_name, value)
                    if field_name in fallback.sources:
                        merged.sources[field_name] = fallback.sources[field_name]
                    if field_name in fallback.source_updated_at:
                        merged.source_updated_at[field_name] = (
                            fallback.source_updated_at[field_name]
                        )
        levels = {**fallback.wind_speed_levels, **primary.wind_speed_levels}
        merged.wind_speed_levels = levels
        if (scored_wind := self._wind_for_flight_ceiling(levels)) is not None:
            max_height, max_wind = scored_wind
            if merged.wind_speed is None or max_wind > merged.wind_speed:
                merged.wind_speed = max_wind
                if max_height in fallback.wind_speed_levels:
                    merged.sources["wind_speed"] = fallback.sources.get(
                        "wind_speed", "Open-Meteo"
                    )
                    if "wind_speed" in fallback.source_updated_at:
                        merged.source_updated_at["wind_speed"] = (
                            fallback.source_updated_at["wind_speed"]
                        )
        if merged.provider_observed_at is None:
            merged.provider_observed_at = fallback.provider_observed_at
        merged.errors.update(fallback.errors)
        return merged

    def _wind_for_flight_ceiling(
        self, levels: dict[str, float]
    ) -> tuple[str, float] | None:
        """Return the strongest model wind at or below the planned ceiling."""
        ceiling = get_thresholds(self.config).flight_altitude_max
        eligible = {
            height: speed
            for height, speed in levels.items()
            if (height_m := _as_float(height.removesuffix("m"))) is not None
            and height_m <= ceiling
        }
        if not eligible:
            return None
        return max(eligible.items(), key=lambda item: item[1])

    async def _fetch_openmeteo(self) -> FlightData:
        params = {
            "latitude": round(self._lat, 3),
            "longitude": round(self._lon, 3),
            "current": ",".join(
                (
                    "temperature_2m",
                    "precipitation",
                    "precipitation_probability",
                    "wind_speed_10m",
                    "wind_speed_80m",
                    "wind_speed_120m",
                    "wind_gusts_10m",
                    "wind_direction_10m",
                    "visibility",
                    "cloud_cover",
                    "cloud_cover_low",
                    "weather_code",
                )
            ),
            "wind_speed_unit": "ms",
            "timezone": "UTC",
            "forecast_days": 1,
        }
        async with self._session.get(
            OPENMETEO_API_URL,
            params=params,
            timeout=aiohttp.ClientTimeout(total=15),
        ) as response:
            response.raise_for_status()
            payload = await response.json()

        current = payload["current"]
        levels = {
            height: value
            for height, key in (
                ("10m", "wind_speed_10m"),
                ("80m", "wind_speed_80m"),
                ("120m", "wind_speed_120m"),
            )
            if (value := _as_float(current.get(key))) is not None
        }
        precipitation = _as_float(current.get("precipitation"))
        weather_code = _as_float(current.get("weather_code"))
        precipitation_active = None
        if precipitation is not None or weather_code is not None:
            precipitation_active = bool(
                (precipitation is not None and precipitation > 0)
                or (weather_code is not None and weather_code >= 51)
            )

        data = FlightData(
            wind_speed=(
                scored_wind[1]
                if (scored_wind := self._wind_for_flight_ceiling(levels)) is not None
                else None
            ),
            wind_speed_levels=levels,
            gust_speed=_as_float(current.get("wind_gusts_10m")),
            wind_direction=_as_float(current.get("wind_direction_10m")),
            temperature=_as_float(current.get("temperature_2m")),
            precipitation_active=precipitation_active,
            precipitation_amount=precipitation,
            precipitation_probability=_as_float(
                current.get("precipitation_probability")
            ),
            visibility=(
                visibility_m / 1000.0
                if (visibility_m := _as_float(current.get("visibility"))) is not None
                else None
            ),
            cloud_cover=_as_float(current.get("cloud_cover")),
            low_cloud_cover=_as_float(current.get("cloud_cover_low")),
            provider_observed_at=_parse_datetime(current.get("time")),
        )
        for field_name in _WEATHER_FIELDS:
            if getattr(data, field_name) is not None:
                data.sources[field_name] = "Open-Meteo"
                if data.provider_observed_at is not None:
                    data.source_updated_at[field_name] = data.provider_observed_at
        return data

    async def _fetch_dmi(self) -> FlightData:
        """Fetch DMI HARMONIE fields through Open-Meteo's model endpoint."""
        params = {
            "latitude": round(self._lat, 3),
            "longitude": round(self._lon, 3),
            "models": "dmi_seamless",
            "current": ",".join(
                (
                    "temperature_2m",
                    "precipitation",
                    "wind_speed_10m",
                    "wind_speed_50m",
                    "wind_speed_100m",
                    "wind_speed_150m",
                    "wind_gusts_10m",
                    "wind_direction_10m",
                    "visibility",
                    "cloud_cover",
                    "cloud_cover_low",
                    "cloud_cover_2m",
                    "cloud_base",
                    "weather_code",
                )
            ),
            "wind_speed_unit": "ms",
            "timezone": "UTC",
            "forecast_days": 1,
        }
        async with self._session.get(
            OPENMETEO_API_URL,
            params=params,
            timeout=aiohttp.ClientTimeout(total=15),
        ) as response:
            response.raise_for_status()
            payload = await response.json()

        current = payload["current"]
        levels = {
            height: value
            for height, key in (
                ("10m", "wind_speed_10m"),
                ("50m", "wind_speed_50m"),
                ("100m", "wind_speed_100m"),
                ("150m", "wind_speed_150m"),
            )
            if (value := _as_float(current.get(key))) is not None
        }
        precipitation = _as_float(current.get("precipitation"))
        weather_code = _as_float(current.get("weather_code"))
        precipitation_active = None
        if precipitation is not None or weather_code is not None:
            precipitation_active = bool(
                (precipitation is not None and precipitation > 0)
                or (weather_code is not None and weather_code >= 51)
            )

        cloud_base = _cloud_base_to_m(current.get("cloud_base"))

        data = FlightData(
            wind_speed=(
                scored_wind[1]
                if (scored_wind := self._wind_for_flight_ceiling(levels)) is not None
                else None
            ),
            wind_speed_levels=levels,
            gust_speed=_as_float(current.get("wind_gusts_10m")),
            wind_direction=_as_float(current.get("wind_direction_10m")),
            temperature=_as_float(current.get("temperature_2m")),
            precipitation_active=precipitation_active,
            precipitation_amount=precipitation,
            visibility=(
                visibility_m / 1000.0
                if (visibility_m := _as_float(current.get("visibility"))) is not None
                else None
            ),
            cloud_cover=_as_float(current.get("cloud_cover")),
            low_cloud_cover=_as_float(current.get("cloud_cover_low")),
            fog_cover=_as_float(current.get("cloud_cover_2m")),
            cloud_base=cloud_base,
            provider_observed_at=_parse_datetime(current.get("time")),
        )
        for field_name in _WEATHER_FIELDS:
            if getattr(data, field_name) is not None:
                data.sources[field_name] = "DMI HARMONIE via Open-Meteo"
                if data.provider_observed_at is not None:
                    data.source_updated_at[field_name] = data.provider_observed_at
        return data

    async def _fetch_metno(self) -> FlightData:
        params = {"lat": round(self._lat, 3), "lon": round(self._lon, 3)}
        headers = {"User-Agent": METNO_USER_AGENT}
        async with self._session.get(
            METNO_API_URL,
            params=params,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=15),
        ) as response:
            response.raise_for_status()
            payload = await response.json()

        timeseries = payload["properties"]["timeseries"]
        current = timeseries[0]
        instant = current["data"]["instant"]["details"]
        data = FlightData(
            wind_speed=_as_float(instant.get("wind_speed")),
            gust_speed=_as_float(instant.get("wind_speed_of_gust")),
            wind_direction=_as_float(instant.get("wind_from_direction")),
            temperature=_as_float(instant.get("air_temperature")),
            cloud_cover=_as_float(instant.get("cloud_area_fraction")),
            low_cloud_cover=_as_float(instant.get("cloud_area_fraction_low")),
            fog_cover=_as_float(instant.get("fog_area_fraction")),
            provider_observed_at=_parse_datetime(current.get("time")),
        )
        for field_name in _WEATHER_FIELDS:
            if getattr(data, field_name) is not None:
                data.sources[field_name] = "MET Norway"
                if data.provider_observed_at is not None:
                    data.source_updated_at[field_name] = data.provider_observed_at
        if data.wind_speed is not None:
            data.wind_speed_levels = {"10m": data.wind_speed}
        return data

    async def _fetch_kp(
        self,
    ) -> tuple[float | None, datetime | None, dict[str, str]]:
        errors: dict[str, str] = {}
        try:
            value, observed_at = await self._fetch_kp_endpoint(
                KP_NOAA_1M_URL,
                "estimated_kp",
                max_age=timedelta(minutes=30),
            )
            if value is not None:
                return value, observed_at, errors
        except (TimeoutError, aiohttp.ClientError, KeyError, TypeError, ValueError):
            pass

        try:
            value, observed_at = await self._fetch_kp_endpoint(
                KP_NOAA_3H_URL,
                "Kp",
                max_age=timedelta(hours=6),
            )
            if value is not None:
                return value, observed_at, errors
        except (TimeoutError, aiohttp.ClientError, KeyError, TypeError, ValueError):
            pass

        errors["kp"] = "NOAA Kp data unavailable or stale"
        return None, None, errors

    async def _fetch_kp_endpoint(
        self, url: str, field_name: str, max_age: timedelta
    ) -> tuple[float | None, datetime | None]:
        async with self._session.get(
            url, timeout=aiohttp.ClientTimeout(total=10)
        ) as response:
            response.raise_for_status()
            payload = await response.json(content_type=None)

        if not isinstance(payload, list):
            return None, None
        now = datetime.now(UTC)
        for row in reversed(payload):
            if not isinstance(row, dict):
                continue
            value = _as_float(row.get(field_name))
            observed_at = _parse_datetime(row.get("time_tag"))
            if value is None or observed_at is None:
                continue
            if now - observed_at <= max_age:
                return value, observed_at
        return None, None

    def _apply_weather_entity(self, data: FlightData) -> None:
        entity_id = self.config.get(CONF_WEATHER_ENTITY)
        state = self.hass.states.get(entity_id) if entity_id else None
        if state is None or state.state in {STATE_UNKNOWN, STATE_UNAVAILABLE}:
            return

        attrs = state.attributes
        source = entity_id
        candidates: tuple[
            tuple[str, str, Callable[[float, str | None], float | None]], ...
        ] = (
            ("wind_speed", "wind_speed", _speed_to_ms),
            ("gust_speed", "wind_gust_speed", _speed_to_ms),
            ("temperature", "temperature", _temperature_to_c),
            ("visibility", "visibility", _distance_to_km),
        )
        units = {
            "wind_speed": attrs.get("wind_speed_unit"),
            "gust_speed": attrs.get("wind_speed_unit"),
            "temperature": attrs.get("temperature_unit"),
            "visibility": attrs.get("visibility_unit"),
        }
        for field_name, attr_name, converter in candidates:
            raw_value = _as_float(attrs.get(attr_name))
            if raw_value is not None:
                converted = converter(raw_value, units[field_name])
                if converted is not None:
                    setattr(data, field_name, converted)
                    data.sources[field_name] = source
                    data.source_updated_at[field_name] = state.last_updated

        for field_name, attr_name in (
            ("wind_direction", "wind_bearing"),
            ("cloud_cover", "cloud_coverage"),
            ("precipitation_probability", "precipitation_probability"),
        ):
            value = _as_float(attrs.get(attr_name))
            if value is not None:
                setattr(data, field_name, value)
                data.sources[field_name] = source
                data.source_updated_at[field_name] = state.last_updated

        data.precipitation_active = state.state in PRECIPITATING_WEATHER_STATES
        data.precipitation_amount = None
        data.sources["precipitation_active"] = source
        data.source_updated_at["precipitation_active"] = state.last_updated
        data.sources.pop("precipitation_amount", None)
        data.source_updated_at.pop("precipitation_amount", None)

    def _apply_direct_local_entities(self, data: FlightData) -> None:
        self._apply_numeric_entity(
            data, "wind_speed", CONF_LOCAL_WIND_ENTITY, _speed_to_ms
        )
        self._apply_numeric_entity(
            data, "gust_speed", CONF_LOCAL_GUST_ENTITY, _speed_to_ms
        )
        self._apply_numeric_entity(
            data,
            "temperature",
            CONF_LOCAL_TEMPERATURE_ENTITY,
            _temperature_to_c,
        )
        self._apply_numeric_entity(
            data,
            "visibility",
            CONF_LOCAL_VISIBILITY_ENTITY,
            _distance_to_km,
        )
        self._apply_numeric_entity(data, "cloud_cover", CONF_LOCAL_CLOUD_COVER_ENTITY)
        self._apply_numeric_entity(
            data, "low_cloud_cover", CONF_LOCAL_LOW_CLOUD_COVER_ENTITY
        )
        self._apply_numeric_entity(
            data,
            "cloud_base",
            CONF_LOCAL_CLOUD_BASE_ENTITY,
            _distance_to_m,
        )
        self._apply_numeric_entity(
            data,
            "precipitation_probability",
            CONF_LOCAL_PRECIPITATION_PROBABILITY_ENTITY,
        )
        self._apply_numeric_entity(data, "illuminance", CONF_LOCAL_ILLUMINANCE_ENTITY)
        self._apply_numeric_entity(data, "satellite_count", CONF_LOCAL_SATELLITE_ENTITY)

        precip_entity_id = self.config.get(CONF_LOCAL_PRECIPITATION_ENTITY)
        precip_state = (
            self.hass.states.get(precip_entity_id) if precip_entity_id else None
        )
        if precip_state is not None and precip_state.state not in {
            STATE_UNKNOWN,
            STATE_UNAVAILABLE,
        }:
            if precip_state.entity_id.startswith("binary_sensor."):
                data.precipitation_active = precip_state.state == "on"
                data.precipitation_amount = None
                data.sources["precipitation_active"] = precip_entity_id
                data.source_updated_at["precipitation_active"] = (
                    precip_state.last_updated
                )
                data.sources.pop("precipitation_amount", None)
                data.source_updated_at.pop("precipitation_amount", None)
            elif (value := _as_float(precip_state.state)) is not None:
                data.precipitation_amount = value
                data.precipitation_active = value > 0
                data.sources["precipitation_active"] = precip_entity_id
                data.sources["precipitation_amount"] = precip_entity_id
                data.source_updated_at["precipitation_active"] = (
                    precip_state.last_updated
                )
                data.source_updated_at["precipitation_amount"] = (
                    precip_state.last_updated
                )

        if (
            self.config.get(CONF_LOCAL_ILLUMINANCE_ENTITY)
            and data.illuminance is not None
        ):
            data.illuminance_estimated = False

    def _apply_numeric_entity(
        self,
        data: FlightData,
        field_name: str,
        option_key: str,
        converter: Callable[[float, str | None], float | None] | None = None,
    ) -> None:
        entity_id = self.config.get(option_key)
        state = self.hass.states.get(entity_id) if entity_id else None
        if state is None or state.state in {STATE_UNKNOWN, STATE_UNAVAILABLE}:
            return
        value = _as_float(state.state)
        if value is None:
            return
        if converter is not None:
            value = converter(value, state.attributes.get("unit_of_measurement"))
        if value is None:
            return
        setattr(data, field_name, value)
        data.sources[field_name] = entity_id
        data.source_updated_at[field_name] = state.last_updated

    def _apply_twilight(self, data: FlightData) -> None:
        now = datetime.now(UTC)
        observer = Observer(latitude=self._lat, longitude=self._lon)
        data.solar_elevation = round(float(astral_elevation(observer, now)), 2)
        data.sources["solar_elevation"] = "Astral"
        data.source_updated_at["solar_elevation"] = now

        if not data.illuminance_estimated and data.illuminance is not None:
            return
        if data.cloud_cover is None:
            data.illuminance = None
            data.sources.pop("illuminance", None)
            data.source_updated_at.pop("illuminance", None)
            return
        data.illuminance = estimate_outdoor_illuminance(
            data.solar_elevation, data.cloud_cover
        )
        data.illuminance_estimated = True
        data.sources["illuminance"] = "Estimated from solar elevation and cloud cover"
        data.source_updated_at["illuminance"] = now
