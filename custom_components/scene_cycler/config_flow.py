"""Configure Scene Cycler cycles."""

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_NAME
from homeassistant.helpers import selector

from .const import CONF_FOLLOW_SCENES, CONF_SCENES, CONF_START_OVER_LIGHTS, CONF_TRANSITION, DOMAIN


def _suggest(values, key):
    return {"suggested_value": values[key]} if values.get(key) is not None else None


def _schema(values=None):
    values = values or {}
    fields = {
        vol.Required(CONF_NAME, default=values.get(CONF_NAME, "")): str,
        vol.Required(CONF_SCENES, default=values.get(CONF_SCENES, [])): selector.selector(
            {"entity": {"filter": [{"domain": "scene"}], "multiple": True, "reorder": True}}
        ),
        # Optional fields suggest the saved value instead of defaulting to it, so clearing one removes it.
        vol.Optional(CONF_START_OVER_LIGHTS, description=_suggest(values, CONF_START_OVER_LIGHTS)): selector.selector(
            {"target": {"entity": {"domain": "light"}}}
        ),
        vol.Required(CONF_FOLLOW_SCENES, default=values.get(CONF_FOLLOW_SCENES, True)): bool,
        vol.Optional(CONF_TRANSITION, description=_suggest(values, CONF_TRANSITION)): selector.selector(
            {"number": {"min": 0, "max": 300, "step": 0.1, "unit_of_measurement": "s", "mode": "box"}}
        ),
    }
    return vol.Schema(fields)


def _errors(values):
    if not values[CONF_NAME].strip():
        return {"base": "name_required"}
    scenes = values[CONF_SCENES]
    if not scenes or len(scenes) != len(set(scenes)):
        return {"base": "invalid_scenes"}
    return {}


class SceneCyclerConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Create an independently configured cycle."""

    VERSION = 1
    MINOR_VERSION = 4

    async def async_step_user(self, user_input=None):
        errors = _errors(user_input) if user_input is not None else {}
        if user_input is not None and not errors:
            user_input[CONF_NAME] = user_input[CONF_NAME].strip()
            return self.async_create_entry(title=user_input[CONF_NAME], data=user_input)
        return self.async_show_form(step_id="user", data_schema=_schema(user_input), errors=errors)

    @staticmethod
    def async_get_options_flow(config_entry):
        return SceneCyclerOptionsFlow()


class SceneCyclerOptionsFlow(config_entries.OptionsFlow):
    """Edit the cycle while preserving its entry ID."""

    async def async_step_init(self, user_input=None):
        errors = _errors(user_input) if user_input is not None else {}
        if user_input is not None and not errors:
            user_input[CONF_NAME] = user_input[CONF_NAME].strip()
            self.hass.config_entries.async_update_entry(self.config_entry, title=user_input[CONF_NAME])
            return self.async_create_entry(data=user_input)
        values = user_input if user_input is not None else (self.config_entry.options or self.config_entry.data)
        return self.async_show_form(step_id="init", data_schema=_schema(values), errors=errors)
