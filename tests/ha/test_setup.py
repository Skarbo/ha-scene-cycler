"""Setup, runtime data, actions and unload in a real Home Assistant instance."""

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.scene_cycler.const import DOMAIN
from custom_components.scene_cycler.cycle import SceneCycle

SELECT = "select.evening_scene"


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
