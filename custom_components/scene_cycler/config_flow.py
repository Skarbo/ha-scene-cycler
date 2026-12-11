"""Configure Scene Cycler cycles."""

import math

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_NAME
from homeassistant.data_entry_flow import section
from homeassistant.helpers import selector

from .const import CONF_FOLLOW_SCENES, CONF_SCENES, CONF_START_OVER_LIGHTS, CONF_TRANSITION, DOMAIN
from .cycle import prune_rules, scene_labels


def _suggest(values, key):
    return {"suggested_value": values[key]} if values.get(key) is not None else None


def _schema(values=None):
    values = values or {}
    fields = {
        vol.Required(CONF_NAME, default=values.get(CONF_NAME, "")): str,
    }
    fields[vol.Optional("start_mode", default=values.get("start_mode", "default"))] = selector.selector({
        "select": {"mode": "dropdown", "translation_key": "start_mode", "options": ["default", "time", "illuminance", "sun"]}
    })
    fields[vol.Required(CONF_SCENES, default=values.get(CONF_SCENES, []))] = selector.selector(
        {"entity": {"filter": [{"domain": "scene"}], "multiple": True, "reorder": True}}
    )
    # Optional fields suggest saved values so clearing one removes it.
    fields[vol.Optional(CONF_START_OVER_LIGHTS, description=_suggest(values, CONF_START_OVER_LIGHTS))] = selector.selector(
        {"target": {"entity": {"domain": "light"}}}
    )
    fields[vol.Optional("illuminance_sensor", description=_suggest(values, "illuminance_sensor"))] = selector.selector(
        {"entity": {"filter": [{"domain": "sensor", "device_class": "illuminance"}]}}
    )
    fields[vol.Optional("advanced")] = section(vol.Schema({
        vol.Optional(CONF_FOLLOW_SCENES, default=values.get(CONF_FOLLOW_SCENES, True)): bool,
        vol.Optional("off_step", default=values.get("off_step", False)): bool,
        vol.Optional(CONF_TRANSITION, description=_suggest(values, CONF_TRANSITION)): selector.selector(
            {"number": {"min": 0, "max": 300, "step": 0.1, "unit_of_measurement": "s", "mode": "box"}}
        ),
    }), {"collapsed": True})
    return vol.Schema(fields)


def _flatten(values):
    """Store advanced settings alongside existing cycle options."""
    result = dict(values)
    advanced = result.pop("advanced", {})
    result.update(advanced)
    if CONF_FOLLOW_SCENES not in result:
        result[CONF_FOLLOW_SCENES] = True
    return result


def _errors(values):
    if not values[CONF_NAME].strip():
        return {"base": "name_required"}
    scenes = values[CONF_SCENES]
    if not scenes or len(scenes) != len(set(scenes)):
        return {"base": "invalid_scenes"}
    return {}


class StartingRulesFlow:
    """Edit starting-scene rules in either configuration flow."""

    def _scene_labels(self):
        def name(entity_id):
            state = self.hass.states.get(entity_id)
            return state.name if state else None
        return scene_labels(self.values[CONF_SCENES], name)

    async def async_step_rules(self, user_input=None):
        mode = self.values["start_mode"]
        rules = self.values.get(f"{mode}_rules", [])
        labels = self._scene_labels()
        if mode == "time" and rules:
            ordered = sorted(rules, key=lambda rule: rule["time"])
            def display_time(value):
                return value[:5] if value.endswith(":00") else value
            summary = "\n\n".join(
                f"**{display_time(rule['time'])}** — {labels.get(rule['scene'], rule['scene'])}  \n"
                f"Until {display_time(ordered[(index + 1) % len(ordered)]['time'])}"
                for index, rule in enumerate(ordered)
            )
        else:
            summary = "\n".join(
                f"{rule['minimum']} {'°' if mode == 'sun' else 'lx'}: {labels.get(rule['scene'], rule['scene'])}" for rule in rules
            ) or "No rules"
        options = ["add_rule"]
        if rules:
            options.append("edit_rule")
            options.append("remove_rule")
        if mode == "illuminance":
            options.append("sensor")
        options.append("finish_rules")
        return self.async_show_menu(step_id="rules", menu_options=options, description_placeholders={"rules": summary})

    async def async_step_add_rule(self, user_input=None):
        return await self._rule_form("add_sun_rule" if self.values["start_mode"] == "sun" else "add_rule", user_input)

    async def async_step_add_sun_rule(self, user_input=None):
        return await self._rule_form("add_sun_rule", user_input)

    async def async_step_edit_rule(self, user_input=None):
        rules = self.values[f"{self.values['start_mode']}_rules"]
        if user_input is not None:
            self._edit_index = int(user_input["rule"])
            return await self.async_step_edit_rule_details()
        labels = self._scene_labels()
        choices = {str(i): f"{rule.get('time', rule.get('minimum'))}: {labels.get(rule['scene'], rule['scene'])}" for i, rule in enumerate(rules)}
        return self.async_show_form(step_id="edit_rule", data_schema=vol.Schema({vol.Required("rule"): vol.In(choices)}))

    async def async_step_edit_rule_details(self, user_input=None):
        return await self._rule_form("edit_sun_rule_details" if self.values["start_mode"] == "sun" else "edit_rule_details", user_input, self._edit_index)

    async def async_step_edit_sun_rule_details(self, user_input=None):
        return await self._rule_form("edit_sun_rule_details", user_input, self._edit_index)

    async def _rule_form(self, step, user_input=None, edit_index=None):
        mode = self.values["start_mode"]
        key = "time" if mode == "time" else "minimum"
        rules = self.values.setdefault(f"{mode}_rules", [])
        errors = {}
        if user_input is not None:
            value = user_input[key]
            if key == "time":
                parts = str(value).split(":")
                value = f"{int(parts[0]):02d}:{int(parts[1]):02d}:{int(parts[2]) if len(parts) > 2 else 0:02d}"
            elif not math.isfinite(value) or (mode == "illuminance" and value < 0) or (mode == "sun" and not -90 <= value <= 90):
                errors["base"] = "invalid_threshold"
            if any(rule[key] == value for i, rule in enumerate(rules) if i != edit_index):
                errors["base"] = "duplicate_rule"
            if not errors:
                if edit_index is not None:
                    rules.pop(edit_index)
                rules.append({key: value, "scene": user_input["scene"]})
                rules.sort(key=lambda rule: rule[key])
                return await self.async_step_rules()
        field = selector.selector({"time": {}}) if mode == "time" else selector.selector(
            {"number": {"min": -90 if mode == "sun" else 0, "max": 90 if mode == "sun" else 1000000, "step": "any", "mode": "box", "unit_of_measurement": "°" if mode == "sun" else "lx"}}
        )
        current = rules[edit_index] if edit_index is not None else {}
        return self.async_show_form(step_id=step, data_schema=vol.Schema({
            vol.Required(key, **({"default": current[key]} if key in current else {})): field,
            vol.Required("scene", **({"default": current["scene"]} if current else {})): vol.In(self._scene_labels()),
        }), errors=errors)

    async def async_step_remove_rule(self, user_input=None):
        mode = self.values["start_mode"]
        rules = self.values[f"{mode}_rules"]
        if user_input is not None:
            rules.pop(int(user_input["rule"]))
            return await self.async_step_rules()
        labels = self._scene_labels()
        choices = {str(i): f"{rule.get('time', rule.get('minimum'))}: {labels.get(rule['scene'], rule['scene'])}" for i, rule in enumerate(rules)}
        return self.async_show_form(step_id="remove_rule", data_schema=vol.Schema({vol.Required("rule"): vol.In(choices)}))

    async def async_step_sensor(self, user_input=None):
        if user_input is not None:
            self.values["illuminance_sensor"] = user_input["illuminance_sensor"]
            return await self.async_step_rules()
        return self.async_show_form(step_id="sensor", data_schema=vol.Schema({
            vol.Required("illuminance_sensor", description=_suggest(self.values, "illuminance_sensor")): selector.selector(
                {"entity": {"filter": [{"domain": "sensor", "device_class": "illuminance"}]}}
            )
        }))

    async def async_step_finish_rules(self, user_input=None):
        return self._finish()


class SceneCyclerConfigFlow(StartingRulesFlow, config_entries.ConfigFlow, domain=DOMAIN):
    """Create an independently configured cycle."""

    VERSION = 1
    MINOR_VERSION = 4

    async def async_step_user(self, user_input=None):
        errors = _errors(user_input) if user_input is not None else {}
        if user_input is not None and not errors:
            user_input = _flatten(user_input)
            user_input[CONF_NAME] = user_input[CONF_NAME].strip()
            self.values = user_input
            if self.values.get("start_mode", "default") != "default":
                return await self.async_step_rules()
            return self._finish()
        return self.async_show_form(step_id="user", data_schema=_schema(user_input), errors=errors)

    def _finish(self):
        if self.values.get("start_mode") == "default":
            self.values.pop("start_mode", None)
        return self.async_create_entry(title=self.values[CONF_NAME], data=self.values)

    @staticmethod
    def async_get_options_flow(config_entry):
        return SceneCyclerOptionsFlow()


class SceneCyclerOptionsFlow(StartingRulesFlow, config_entries.OptionsFlow):
    """Edit the cycle while preserving its entry ID."""

    async def async_step_init(self, user_input=None):
        errors = _errors(user_input) if user_input is not None else {}
        if user_input is not None and not errors:
            advanced_present = "advanced" in user_input
            user_input = _flatten(user_input)
            user_input[CONF_NAME] = user_input[CONF_NAME].strip()
            old = self.config_entry.options or self.config_entry.data
            if not advanced_present:
                user_input[CONF_FOLLOW_SCENES] = old.get(CONF_FOLLOW_SCENES, True)
                user_input["off_step"] = old.get("off_step", False)
                if CONF_TRANSITION in old:
                    user_input[CONF_TRANSITION] = old[CONF_TRANSITION]
            self.values = prune_rules({**old, **user_input}, user_input[CONF_SCENES])
            for key in (CONF_START_OVER_LIGHTS, CONF_TRANSITION, "illuminance_sensor"):
                if key not in user_input:
                    self.values.pop(key, None)
            if self.values.get("start_mode", "default") != "default":
                return await self.async_step_rules()
            return self._finish()
        values = user_input if user_input is not None else (self.config_entry.options or self.config_entry.data)
        return self.async_show_form(step_id="init", data_schema=_schema(values), errors=errors)

    def _finish(self):
        self.hass.config_entries.async_update_entry(self.config_entry, title=self.values[CONF_NAME])
        if self.values.get("start_mode") == "default":
            self.values.pop("start_mode", None)
        return self.async_create_entry(data=self.values)
