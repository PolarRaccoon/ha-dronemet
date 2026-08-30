"""Weather-aware twilight estimation for configured flight coordinates."""

from __future__ import annotations

import math


def estimate_outdoor_illuminance(solar_elevation: float, cloud_cover: float) -> float:
    """Estimate outdoor illuminance from solar elevation and cloud cover.

    The result is deliberately approximate. It is used to distinguish useful
    daylight, marginal twilight and darkness when no local lux sensor exists.
    """
    cloud_fraction = min(1.0, max(0.0, cloud_cover / 100.0))

    if solar_elevation >= 0.0:
        clear_lux = 400.0 + 120_000.0 * math.sin(math.radians(solar_elevation))
    elif solar_elevation >= -6.0:
        # Log interpolation: roughly 400 lx at the horizon and 3 lx at the
        # end of civil twilight.
        progress = -solar_elevation / 6.0
        clear_lux = 400.0 * ((3.0 / 400.0) ** progress)
    elif solar_elevation >= -12.0:
        # Continue through nautical twilight towards near-darkness.
        progress = (-solar_elevation - 6.0) / 6.0
        clear_lux = 3.0 * ((0.01 / 3.0) ** progress)
    else:
        clear_lux = 0.0

    # Kasten-Czeplak-style cloud attenuation. Overcast retains about 25% of
    # clear-sky illuminance rather than being treated as complete darkness.
    attenuation = 1.0 - 0.75 * (cloud_fraction**3.4)
    return round(max(0.0, clear_lux * attenuation), 1)
