"""Setup, runtime data, actions and unload in a real Home Assistant instance."""

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.scene_cycler.const import DOMAIN
from custom_components.scene_cycler.cycle import SceneCycle

SELECT = "select.evening"


async def setup(hass, scenes=("scene.a", "scene.b"), **values):
    for scene in scenes:
        hass.states.async_set(scene, "unknown", {"friendly_name": scene.split(".")[1].upper()})
    entry = MockConfigEntry(
        domain=DOMAIN, title="Evening", data={"name": "Evening", "scenes": list(scenes), **values},
        version=1, minor_version=4,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_runtime_data_select_and_unload(hass):
    entry = await setup(hass)
    assert isinstance(entry.runtime_data, SceneCycle)
    state = hass.states.get(SELECT)
    assert state.attributes["options"] == ["A", "B"]
    assert state.attributes["scene_entity_ids"] == ["scene.a", "scene.b"]

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert hass.states.get(SELECT).state == "unavailable"


async def test_actions_by_entity_and_area(hass):
    calls = async_mock_service(hass, "scene", "turn_on")
    entry = await setup(hass, transition=1.5)

    await hass.services.async_call(DOMAIN, "next_scene", {"entity_id": SELECT}, blocking=True)
    assert calls[-1].data == {"entity_id": "scene.a", "transition": 1.5}
    assert hass.states.get(SELECT).state == "A"

    await hass.services.async_call(DOMAIN, "go_to_scene", {"entity_id": SELECT, "scene": "scene.b", "transition": 0}, blocking=True)
    assert calls[-1].data == {"entity_id": "scene.b", "transition": 0}
    assert entry.runtime_data.last_scene == "scene.b"

    await hass.services.async_call("select", "select_option", {"entity_id": SELECT, "option": "A"}, blocking=True)
    assert calls[-1].data["entity_id"] == "scene.a" and hass.states.get(SELECT).state == "A"


async def test_missing_scene_raises_issue(hass):
    entry = await setup(hass)
    hass.states.async_remove("scene.b")
    entry2 = MockConfigEntry(
        domain=DOMAIN, title="Broken", data={"name": "Broken", "scenes": ["scene.a", "scene.gone"]},
        version=1, minor_version=4,
    )
    entry2.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry2.entry_id)
    await hass.async_block_till_done()
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"missing_scenes_{entry2.entry_id}")
    assert issue is not None and issue.translation_placeholders == {"cycle": "Broken", "scenes": "scene.gone"}
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"missing_scenes_{entry.entry_id}") is None

    await hass.config_entries.async_remove(entry2.entry_id)
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"missing_scenes_{entry2.entry_id}") is None

async def test_illuminance_start_uses_live_sensor_and_fallback(hass):
    calls = async_mock_service(hass, "scene", "turn_on")
    hass.states.async_set("sensor.test_lux", "80", {"unit_of_measurement": "lx"})
    entry = await setup(hass, start_mode="illuminance", illuminance_sensor="sensor.test_lux",
                        illuminance_rules=[{"minimum": 50, "scene": "scene.b"}], follow_scenes=False)
    await hass.services.async_call(DOMAIN, "previous_scene", {"entity_id": SELECT}, blocking=True)
    assert calls[-1].data["entity_id"] == "scene.b"
    entry.runtime_data.last_scene = None
    hass.states.async_set("sensor.test_lux", "unavailable", {"unit_of_measurement": "lx"})
    await hass.services.async_call(DOMAIN, "next_scene", {"entity_id": SELECT}, blocking=True)
    assert calls[-1].data["entity_id"] == "scene.a"
    entry.runtime_data.last_scene = None
    hass.states.async_set("sensor.test_lux", "80", {"unit_of_measurement": "other"})
    await hass.services.async_call(DOMAIN, "next_scene", {"entity_id": SELECT}, blocking=True)
    assert calls[-1].data["entity_id"] == "scene.a"


async def test_sun_start_uses_elevation_and_fallback(hass):
    calls = async_mock_service(hass, "scene", "turn_on")
    hass.states.async_set("sun.sun", "below_horizon", {"elevation": -4})
    entry = await setup(hass, start_mode="sun", sun_rules=[{"minimum": -6, "scene": "scene.b"}], follow_scenes=False)
    await hass.services.async_call(DOMAIN, "next_scene", {"entity_id": SELECT}, blocking=True)
    assert calls[-1].data["entity_id"] == "scene.b"
    entry.runtime_data.last_scene = None
    hass.states.async_set("sun.sun", "unavailable", {"elevation": -4})
    await hass.services.async_call(DOMAIN, "next_scene", {"entity_id": SELECT}, blocking=True)
    assert calls[-1].data["entity_id"] == "scene.a"


async def test_off_step_turns_off_lights_and_restores_position(hass):
    calls = async_mock_service(hass, "scene", "turn_on")
    off = async_mock_service(hass, "light", "turn_off")
    hass.states.async_set("light.configured", "on")
    entry = await setup(hass, off_step=True, start_over_lights={"entity_id": ["light.configured"]}, follow_scenes=False)
    await hass.services.async_call(DOMAIN, "go_to_scene", {"entity_id": SELECT, "scene": "scene.b"}, blocking=True)
    await hass.services.async_call(DOMAIN, "next_scene", {"entity_id": SELECT}, blocking=True)
    assert off[-1].data["entity_id"] == ["light.configured"]
    assert hass.states.get(SELECT).attributes["off_step_active"] is True
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(SELECT).attributes["off_step_active"] is True
    await hass.services.async_call(DOMAIN, "next_scene", {"entity_id": SELECT}, blocking=True)
    assert calls[-1].data["entity_id"] == "scene.a"


async def test_idle_off_override_context_transition_and_reload(hass, hass_admin_user):
    from homeassistant.core import Context
    calls = async_mock_service(hass, "scene", "turn_on")
    off = async_mock_service(hass, "light", "turn_off")
    hass.states.async_set("light.configured", "on")
    hass.states.async_set("light.override", "on")
    entry = await setup(hass, start_over_lights={"entity_id": ["light.configured"]}, transition=2, follow_scenes=False)
    context = Context(user_id=hass_admin_user.id)
    await hass.services.async_call(DOMAIN, "next_scene", {
        "entity_id": SELECT, "turn_off_on_idle": True, "start_over_lights": {"entity_id": "light.override"},
    }, blocking=True, context=context)
    assert not calls
    assert off[-1].data == {"entity_id": ["light.override"], "transition": 2}
    assert off[-1].context.user_id == hass_admin_user.id
    timestamp = entry.runtime_data.last_step_at
    assert timestamp is not None and entry.runtime_data.last_scene is None
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.last_step_at == timestamp
    # A successful off press counts as recent activity even after reloading.
    await hass.services.async_call(DOMAIN, "previous_scene", {"entity_id": SELECT, "turn_off_on_idle": True}, blocking=True)
    assert calls[-1].data["entity_id"] == "scene.b"
    assert len(off) == 1
    assert hass.states.get("light.configured").state == "on"


async def test_idle_off_area_override_and_empty_target_error(hass):
    from homeassistant.exceptions import ServiceValidationError
    from homeassistant.helpers import area_registry as ar, entity_registry as er
    import pytest
    calls = async_mock_service(hass, "scene", "turn_on")
    off = async_mock_service(hass, "light", "turn_off")
    area = ar.async_get(hass).async_create("Override room")
    light = er.async_get(hass).async_get_or_create("light", "test", "override", suggested_object_id="override")
    light = er.async_get(hass).async_update_entity(light.entity_id, area_id=area.id)
    hass.states.async_set(light.entity_id, "on")
    hass.states.async_set("light.configured", "on")
    entry = await setup(hass, start_over_lights={"entity_id": ["light.configured"]}, follow_scenes=False)
    await hass.services.async_call(DOMAIN, "previous_scene", {
        "entity_id": SELECT, "turn_off_on_idle": True, "start_over_lights": {"area_id": area.id}, "transition": 0,
    }, blocking=True)
    assert off[-1].data == {"entity_id": [light.entity_id], "transition": 0}
    before = entry.runtime_data.last_step_at
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(DOMAIN, "next_scene", {
            "entity_id": SELECT, "turn_off_on_idle": True, "start_over_lights": {},
        }, blocking=True)
    assert err.value.translation_key == "no_controlled_lights"
    assert entry.runtime_data.last_step_at == before and not calls


async def test_bypass_ignores_off_lights_and_time_rules_without_changing_configuration(hass):
    calls = async_mock_service(hass, "scene", "turn_on")
    hass.states.async_set("light.room", "off")
    entry = await setup(hass, scenes=("scene.a", "scene.b", "scene.c"), follow_scenes=False,
                        start_mode="time", time_rules=[{"time": "00:00:00", "scene": "scene.b"}],
                        start_over_lights={"entity_id": ["light.room"]})
    await hass.services.async_call(DOMAIN, "next_scene", {"entity_id": SELECT}, blocking=True)
    assert calls[-1].data["entity_id"] == "scene.b"
    await hass.services.async_call(DOMAIN, "next_scene", {"entity_id": SELECT, "ignore_starting_scene": True}, blocking=True)
    assert calls[-1].data["entity_id"] == "scene.c"
    await hass.services.async_call(DOMAIN, "previous_scene", {"entity_id": SELECT, "ignore_starting_scene": True}, blocking=True)
    assert calls[-1].data["entity_id"] == "scene.b"
    assert entry.data["start_mode"] == "time" and entry.options == {}


async def test_invalid_idle_minutes_are_rejected_before_actions(hass):
    import voluptuous as vol
    import pytest
    await setup(hass)
    for value in (0, -1, float("inf"), float("nan"), "bad"):
        with pytest.raises(vol.Invalid):
            await hass.services.async_call(DOMAIN, "next_scene", {"entity_id": SELECT, "turn_off_on_idle": True, "idle_minutes": value}, blocking=True)


async def test_idle_minutes_alone_does_not_enable_turn_off(hass):
    calls = async_mock_service(hass, "scene", "turn_on")
    off = async_mock_service(hass, "light", "turn_off")
    hass.states.async_set("light.room", "on")
    entry = await setup(hass, start_over_lights={"entity_id": ["light.room"]}, follow_scenes=False)
    assert entry.runtime_data.last_step_at is None
    await hass.services.async_call(DOMAIN, "next_scene", {
        "entity_id": SELECT, "idle_minutes": .001,
    }, blocking=True)
    assert calls[-1].data["entity_id"] == "scene.a" and not off
