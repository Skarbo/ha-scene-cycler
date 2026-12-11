"""Administrator actions that change a cycle's scenes, mode and starting-scene rules."""

import math

import voluptuous as vol
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.service import async_extract_entity_ids, async_register_admin_service

from . import cycle
from .const import (
    ATTR_POSITION, ATTR_SCENE, CONF_SCENES, DOMAIN,
    SERVICE_ADD_SCENE, SERVICE_MOVE_SCENE, SERVICE_REMOVE_SCENE,
)

SCENE = vol.All(cv.entity_id, cv.entity_domain("scene"))
POSITION = vol.All(vol.Coerce(int), vol.Range(min=1))

# Cycle errors and their translation keys; each takes the scene and the cycle's title.
ERRORS = (
    (cycle.SceneNotInCycle, "scene_not_in_cycle"),
    (cycle.SceneAlreadyInCycle, "scene_already_in_cycle"),
    (cycle.LastScene, "last_scene"),
)

# Entry IDs whose reload an action runs itself; the update listener skips them.
RELOADING = f"{DOMAIN}_reloading"


def reloading(hass):
    return hass.data.setdefault(RELOADING, set())


def _add(hass, call):
    scene = call.data[ATTR_SCENE]
    if hass.states.get(scene) is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="scene_not_found", translation_placeholders={"scene": scene},
        )
    return lambda scenes: cycle.add_scene(scenes, scene, call.data.get(ATTR_POSITION))


def _remove(hass, call):
    return lambda scenes: cycle.remove_scene(scenes, call.data[ATTR_SCENE])


def _move(hass, call):
    return lambda scenes: cycle.move_scene(scenes, call.data[ATTR_SCENE], call.data[ATTR_POSITION])


SERVICES = (
    (SERVICE_ADD_SCENE, {vol.Required(ATTR_SCENE): SCENE, vol.Optional(ATTR_POSITION): POSITION}, _add),
    (SERVICE_REMOVE_SCENE, {vol.Required(ATTR_SCENE): SCENE}, _remove),
    (SERVICE_MOVE_SCENE, {vol.Required(ATTR_SCENE): SCENE, vol.Required(ATTR_POSITION): POSITION}, _move),
)


def async_register_manage_services(hass):
    """Register the actions; Home Assistant refuses them for users who are not administrators."""
    for service, fields, change in SERVICES:
        async def handle(call, change=change):
            await _async_change_scenes(hass, call, change(hass, call))
        async_register_admin_service(hass, DOMAIN, service, handle, cv.make_entity_service_schema(fields))
    async_register_admin_service(
        hass, DOMAIN, "set_starting_scene", _starting_handler(hass), cv.make_entity_service_schema({
            vol.Required("start_mode"): vol.In(("default", "time", "illuminance", "sun")),
            vol.Required("time_rules"): [{vol.Required("time"): cv.time, vol.Required("scene"): SCENE}],
            vol.Required("illuminance_rules"): [{vol.Required("minimum"): vol.Coerce(float), vol.Required("scene"): SCENE}],
            vol.Optional("sun_rules"): [{vol.Required("minimum"): vol.Coerce(float), vol.Required("scene"): SCENE}],
            vol.Optional("illuminance_sensor", default=""): str,
        }),
    )


def _starting_handler(hass):
    async def handle(call):
        values = {key: call.data[key] for key in ("start_mode", "time_rules", "illuminance_rules", "sun_rules", "illuminance_sensor") if key in call.data}
        values["time_rules"] = [{**rule, "time": rule["time"].strftime("%H:%M:%S")} for rule in values["time_rules"]]
        for mode, key in (("time", "time"), ("illuminance", "minimum"), ("sun", "minimum")):
            if f"{mode}_rules" not in values:
                continue
            rules = values[f"{mode}_rules"]
            points = [rule[key] for rule in rules]
            if len(points) != len(set(points)) or (mode != "time" and any(not math.isfinite(p) or (mode == "illuminance" and p < 0) or (mode == "sun" and not -90 <= p <= 90) for p in points)):
                raise ServiceValidationError(translation_domain=DOMAIN, translation_key="invalid_rules")
            values[f"{mode}_rules"] = sorted(rules, key=lambda rule: rule[key])
        if values["start_mode"] == "illuminance":
            sensor = hass.states.get(values["illuminance_sensor"])
            if sensor is None or not sensor.entity_id.startswith("sensor.") or sensor.attributes.get("unit_of_measurement") != "lx":
                raise ServiceValidationError(translation_domain=DOMAIN, translation_key="invalid_sensor")
        updates = []
        for entry in await _async_targeted_entries(hass, call):
            old = dict(entry.options or entry.data)
            if any(rule["scene"] not in old[CONF_SCENES] for mode in ("time", "illuminance", "sun") for rule in values.get(f"{mode}_rules", [])):
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="rule_scene_not_in_cycle",
                    translation_placeholders={"cycle": entry.title},
                )
            if any(old.get(key) != value for key, value in values.items()):
                updates.append((entry, {**old, **values}))
        await _async_apply(hass, updates)
    return handle


async def _async_targeted_entries(hass, call):
    """The config entries of the targeted cycle selects, in a stable order without duplicates."""
    registry = er.async_get(hass)
    entries = {}
    for entity_id in sorted(await async_extract_entity_ids(call)):
        item = registry.async_get(entity_id)
        if item is None or item.platform != DOMAIN or item.domain != "select" or not item.config_entry_id:
            continue
        entry = hass.config_entries.async_get_entry(item.config_entry_id)
        if entry is not None:
            entries[entry.entry_id] = entry
    if not entries:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_cycle_targeted")
    return list(entries.values())


async def _async_change_scenes(hass, call, change):
    """Apply change(scenes) to every targeted cycle, or to none if any cycle rejects it, then reload them.

    The action reloads the cycles itself so it returns once they run with the new scenes; their
    saved position is kept.
    """
    updates = []
    for entry in await _async_targeted_entries(hass, call):
        values = dict(entry.options or entry.data)
        try:
            scenes = change(list(values[CONF_SCENES]))
        except cycle.CycleError as err:
            key = next(key for error, key in ERRORS if isinstance(err, error))
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key=key,
                translation_placeholders={"scene": err.scene, "cycle": entry.title},
            ) from err
        if scenes != values[CONF_SCENES]:
            updates.append((entry, cycle.prune_rules({**values, CONF_SCENES: scenes}, scenes)))
    await _async_apply(hass, updates)


async def _async_apply(hass, updates):
    pending = reloading(hass)
    for entry, values in updates:
        pending.add(entry.entry_id)
        try:
            hass.config_entries.async_update_entry(entry, options=values)
            await hass.config_entries.async_reload(entry.entry_id)
        finally:
            pending.discard(entry.entry_id)
