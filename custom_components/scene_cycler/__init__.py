"""Cycle existing Home Assistant scenes."""

import math

import voluptuous as vol
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.service import async_register_platform_entity_service
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    ATTR_SCENE, ATTR_TRANSITION, CONF_FOLLOW_SCENES, CONF_RESET_LIGHT, CONF_SCENES, CONF_START_OVER_LIGHTS,
    CONF_TRANSITION, DOMAIN,
    SERVICE_GO_TO_SCENE, SERVICE_NEXT_SCENE, SERVICE_PREVIOUS_SCENE,
)
from .card import async_register_card
from .cycle import SceneCycle, starting_scene
from .entity import device_info, resolve_lights
from .manage import async_register_manage_services, reloading

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = ["select"]

# Same range as scene.turn_on's transition.
TRANSITION_SCHEMA = {vol.Optional(ATTR_TRANSITION): vol.All(vol.Coerce(float), vol.Clamp(min=0, max=6553))}
GO_TO_SCENE_SCHEMA = {vol.Required(ATTR_SCENE): cv.entity_id, **TRANSITION_SCHEMA}


def _idle_minutes(value):
    value = vol.Coerce(float)(value)
    if not math.isfinite(value) or value <= 0:
        raise vol.Invalid("Idle minutes must be finite and positive")
    return value


STEP_SCHEMA = {
    **TRANSITION_SCHEMA,
    vol.Optional("turn_off_on_idle", default=False): cv.boolean,
    vol.Optional("idle_minutes", default=5): _idle_minutes,
    vol.Optional(CONF_START_OVER_LIGHTS): vol.Schema(cv.TARGET_SERVICE_FIELDS),
    vol.Optional("ignore_starting_scene"): cv.boolean,
}
# Entity actions on the cycles' select entities; extra fields per action (target fields are added by HA).
ENTITY_SERVICES = (
    (SERVICE_NEXT_SCENE, STEP_SCHEMA, "async_next_scene"),
    (SERVICE_PREVIOUS_SCENE, STEP_SCHEMA, "async_previous_scene"),
    (SERVICE_GO_TO_SCENE, GO_TO_SCENE_SCHEMA, "async_go_to_scene"),
)


async def async_setup(hass, config):
    """Register the actions and the dashboard card once for all cycles."""
    await async_register_card(hass)
    for service, schema, method in ENTITY_SERVICES:
        async_register_platform_entity_service(
            hass, DOMAIN, service, entity_domain="select", schema=schema, func=method,
        )
    async_register_manage_services(hass)
    return True


def activation_time(state):
    """A scene state's last activation time, or None if it was never activated or is unavailable."""
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    return dt_util.parse_datetime(state.state)


def external_activation(old_state, new_state):
    """True if a scene state change is an activation: a new activation time on a scene that was
    already there. A scene appearing (startup restore, reload) or returning from unavailable is not."""
    return (
        old_state is not None and old_state.state != STATE_UNAVAILABLE
        and activation_time(new_state) is not None and new_state.state != old_state.state
    )


async def async_setup_entry(hass, entry):
    """Load one cycle and its persistent progress."""
    store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
    saved = await store.async_load() or {}
    values = entry.options or entry.data

    def state(entity_id):
        entity = hass.states.get(entity_id)
        return entity.state if entity is not None else None

    target = values.get(CONF_START_OVER_LIGHTS) or {}

    def start_over_lights():
        # Resolved at each Next so lights added to a chosen area, device or label count.
        if not target:
            return []
        return resolve_lights(hass, target)

    default_transition = values.get(CONF_TRANSITION)

    async def activate(scene, transition=None):
        # An action's transition overrides the cycle's; with neither, the scene uses its own behaviour.
        if transition is None:
            transition = default_transition
        data = {ATTR_ENTITY_ID: scene}
        if transition is not None:
            data[ATTR_TRANSITION] = transition
        await hass.services.async_call("scene", "turn_on", data, blocking=True)

    async def save(scene):
        await store.async_save({"last_scene": scene, "last_step_at": cycle.last_step_at})

    mode = values.get("start_mode", "default")

    def choose_start():
        sensor = hass.states.get(values.get("illuminance_sensor", ""))
        reading = sensor.state if sensor and sensor.attributes.get("unit_of_measurement") == "lx" else None
        if mode == "sun":
            sun = hass.states.get("sun.sun")
            reading = sun.attributes.get("elevation") if sun and sun.state not in ("unknown", "unavailable") else None
        return starting_scene(mode, values.get(f"{mode}_rules", []), values[CONF_SCENES], dt_util.now(), reading)

    cycle = SceneCycle(
        values[CONF_SCENES], start_over_lights, saved.get("last_scene"), state, activate, save,
        choose_start if mode in ("time", "illuminance", "sun") else None,
        last_step_at=saved.get("last_step_at"), off_step=values.get("off_step", False),
    )
    entry.runtime_data = cycle
    if values.get(CONF_FOLLOW_SCENES, True):
        _follow_scenes(hass, entry, cycle)
    _watch_missing_scenes(hass, entry, cycle.scenes)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


def _follow_scenes(hass, entry, cycle):
    """Move the position when a scene of the cycle is turned on elsewhere; fill an unknown position
    from the scenes' last activation times when they appear (e.g. after a restart)."""
    def fill():
        times = {scene: activation_time(hass.states.get(scene)) for scene in cycle.scenes}
        entry.async_create_background_task(hass, cycle.fill_unknown(times), f"{DOMAIN} fill {entry.entry_id}")

    @callback
    def scene_changed(event):
        old_state, new_state = event.data["old_state"], event.data["new_state"]
        if external_activation(old_state, new_state):
            entry.async_create_background_task(
                hass, cycle.follow(event.data["entity_id"]), f"{DOMAIN} follow {entry.entry_id}",
            )
        elif old_state is None and new_state is not None:
            fill()

    entry.async_on_unload(async_track_state_change_event(hass, cycle.scenes, scene_changed))
    fill()


# Wait this long after a scene disappears before raising the issue, so scene reloads do not flash it.
MISSING_SCENES_DELAY = 10


def missing_scenes_issue_id(entry):
    return f"missing_scenes_{entry.entry_id}"


def _watch_missing_scenes(hass, entry, scenes):
    """Keep a Repairs issue listing the cycle's scenes that do not exist, from startup on.

    Checked once Home Assistant has started (scenes load after some cycles) and again shortly after
    any of the scenes appears or disappears. Unloading the cycle removes the issue.
    """
    issue_id = missing_scenes_issue_id(entry)
    pending = None

    @callback
    def check(_now=None):
        nonlocal pending
        pending = None
        missing = [scene for scene in scenes if hass.states.get(scene) is None]
        if missing:
            ir.async_create_issue(
                hass, DOMAIN, issue_id, is_fixable=False, severity=ir.IssueSeverity.WARNING,
                translation_key="missing_scenes",
                translation_placeholders={"cycle": entry.title, "scenes": ", ".join(missing)},
            )
        else:
            ir.async_delete_issue(hass, DOMAIN, issue_id)

    @callback
    def scene_changed(event):
        nonlocal pending
        if (event.data["old_state"] is None) == (event.data["new_state"] is None) or not hass.is_running:
            return
        if pending is not None:
            pending()
        pending = async_call_later(hass, MISSING_SCENES_DELAY, check)

    @callback
    def stop():
        if pending is not None:
            pending()
        ir.async_delete_issue(hass, DOMAIN, issue_id)

    entry.async_on_unload(async_track_state_change_event(hass, scenes, scene_changed))
    entry.async_on_unload(async_at_started(hass, check))
    entry.async_on_unload(stop)


async def _async_reload(hass, entry):
    # The scene list actions reload the cycle themselves.
    if entry.entry_id in reloading(hass):
        return
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass, entry):
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_migrate_entry(hass, entry):
    """Upgrade a cycle's entities, once per step.

    1.1 → 1.2: move the switch's area (or the old button's) to the new cycle device. The pre-switch
    button entity had the entry ID as its unique ID; it is removed here.
    1.2 → 1.3: remove the enable switch and the Next and Previous buttons; only the select remains.
    1.3 → 1.4: move the single reset light into the start-over lights target, in data and options.
    """
    if entry.version != 1:
        return False
    if entry.minor_version < 2:
        entities = er.async_get(hass)
        ids = [entities.async_get_entity_id(domain, DOMAIN, entry.entry_id) for domain in ("switch", "button")]
        registered = [entities.async_get(entity_id) for entity_id in ids if entity_id]
        area = next((item.area_id for item in registered if item.area_id), None)
        if area:
            devices = dr.async_get(hass)
            device = devices.async_get_or_create(config_entry_id=entry.entry_id, **device_info(entry))
            if not device.area_id:
                devices.async_update_device(device.id, area_id=area)
            for item in registered:
                if item.domain == "switch" and item.area_id == area:
                    # Follow the device's area instead of overriding it.
                    entities.async_update_entity(item.entity_id, area_id=None)
        for item in registered:
            if item.domain == "button":
                entities.async_remove(item.entity_id)
        hass.config_entries.async_update_entry(entry, minor_version=2)
    if entry.minor_version < 3:
        entities = er.async_get(hass)
        for domain, unique_id in (
            ("switch", entry.entry_id), ("button", entry.entry_id),
            ("button", f"{entry.entry_id}_next"), ("button", f"{entry.entry_id}_previous"),
        ):
            entity_id = entities.async_get_entity_id(domain, DOMAIN, unique_id)
            if entity_id:
                entities.async_remove(entity_id)
        hass.config_entries.async_update_entry(entry, minor_version=3)
    if entry.minor_version < 4:
        hass.config_entries.async_update_entry(
            entry, data=migrate_reset_light(entry.data), options=migrate_reset_light(entry.options), minor_version=4,
        )
    return True


def migrate_reset_light(values):
    """Return values with reset_light replaced by a start_over_lights target holding that light."""
    values = dict(values)
    light = values.pop(CONF_RESET_LIGHT, None)
    if light and not values.get(CONF_START_OVER_LIGHTS):
        values[CONF_START_OVER_LIGHTS] = {ATTR_ENTITY_ID: [light]}
    return values


async def async_remove_entry(hass, entry):
    """Remove only this cycle's progress (and any leftover issue) when the cycle is deleted."""
    ir.async_delete_issue(hass, DOMAIN, missing_scenes_issue_id(entry))
    await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}").async_remove()
