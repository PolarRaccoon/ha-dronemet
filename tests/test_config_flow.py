"""Regression tests for Home Assistant config-flow schema compatibility."""

import asyncio
from types import SimpleNamespace
from unittest import TestCase, skipUnless

try:
    import homeassistant.config_entries  # noqa: F401
except ModuleNotFoundError:
    HAS_HOME_ASSISTANT = False
else:
    HAS_HOME_ASSISTANT = True


@skipUnless(HAS_HOME_ASSISTANT, "requires a Home Assistant test environment")
class ConfigFlowTests(TestCase):
    """Render config schemas with Home Assistant's real selector validators."""

    def test_all_schemas_render_and_serialize(self) -> None:
        """Ensure every form schema is accepted by Core and its frontend format."""
        from homeassistant.helpers import config_validation as cv
        from voluptuous_serialize import convert

        from custom_components.drone_met.config_flow import (
            DroneMetConfigFlow,
            _limits_schema,
            _local_inputs_schema,
        )
        from custom_components.drone_met.models import (
            MINI_4_PRO_THRESHOLDS,
            thresholds_as_options,
        )

        flow = DroneMetConfigFlow()
        flow.hass = SimpleNamespace(
            config=SimpleNamespace(latitude=54.512345, longitude=9.567891)
        )
        flow.flow_id = "test-flow"
        flow.handler = "drone_met"
        flow.context = {"source": "user"}

        result = asyncio.run(flow.async_step_user())
        schemas = [
            result["data_schema"],
            _limits_schema(thresholds_as_options(MINI_4_PRO_THRESHOLDS)),
            _local_inputs_schema({}),
        ]

        self.assertEqual(result["step_id"], "user")
        for schema in schemas:
            schema({})
            convert(schema, custom_serializer=cv.custom_serializer)
