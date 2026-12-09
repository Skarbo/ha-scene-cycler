"""The add_scene, remove_scene and move_scene administrator actions."""

from unittest.mock import patch

from homeassistant.core import Context
from homeassistant.exceptions import ServiceValidationError, Unauthorized
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.scene_cycler.const import DOMAIN

SELECT = "select.evening_scene"


async def setup(hass, title="Evening", scenes=("scene.a", "scene.b"), options=None):
    for scene in ("scene.a", "scene.b", "scene.c"):
        hass.states.async_set(scene, "unknown", {"friendly_name": scene.split(".")[1].upper()})
    entry = MockConfigEntry(
        domain=DOMAIN, title=title, data={"name": title, "scenes": list(scenes)}, options=options or {},
        version=1, minor_version=4,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def call(hass, service, context=None, **data):
    await hass.services.async_call(DOMAIN, service, {"entity_id": SELECT, **data}, blocking=True, context=context)


async def test_add_move_remove_reload_and_keep_position(hass):
    async_mock_service(hass, "scene", "turn_on")
    entry = await setup(hass, options={"name": "Evening", "scenes": ["scene.a", "scene.b"], "transition": 2})
    await call(hass, "go_to_scene", scene="scene.b")

    await call(hass, "add_scene", scene="scene.c", position=1)
    # The action returns after the cycle reloaded with the new list; other options stay.
    assert entry.options == {"name": "Evening", "scenes": ["scene.c", "scene.a", "scene.b"], "transition": 2}
    assert entry.runtime_data.scenes == ["scene.c", "scene.a", "scene.b"]
    assert hass.states.get(SELECT).attributes["scene_entity_ids"] == ["scene.c", "scene.a", "scene.b"]
    assert hass.states.get(SELECT).state == "B"

    await call(hass, "move_scene", scene="scene.c", position=3)
    assert entry.runtime_data.scenes == ["scene.a", "scene.b", "scene.c"]

    await call(hass, "remove_scene", scene="scene.a")
    assert entry.options["scenes"] == ["scene.b", "scene.c"]
    assert entry.runtime_data.last_scene == "scene.b"


async def test_one_reload_per_change(hass):
    entry = await setup(hass)
    reload = hass.config_entries.async_reload
    with patch.object(hass.config_entries, "async_reload", side_effect=reload) as mock:
        await call(hass, "add_scene", scene="scene.c")
        await hass.async_block_till_done()
    assert mock.call_count == 1
    assert entry.runtime_data.scenes == ["scene.a", "scene.b", "scene.c"]


async def test_options_flow_still_reloads(hass):
    entry = await setup(hass)
    hass.config_entries.async_update_entry(entry, options={"name": "Evening", "scenes": ["scene.b"]})
    await hass.async_block_till_done()
    assert entry.runtime_data.scenes == ["scene.b"]


@pytest.mark.parametrize(
    ("service", "data", "key"),
    [
        ("add_scene", {"scene": "scene.a"}, "scene_already_in_cycle"),
        ("add_scene", {"scene": "scene.gone"}, "scene_not_found"),
        ("remove_scene", {"scene": "scene.c"}, "scene_not_in_cycle"),
        ("move_scene", {"scene": "scene.c", "position": 1}, "scene_not_in_cycle"),
    ],
)
async def test_errors_change_nothing(hass, service, data, key):
    entry = await setup(hass)
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, service, **data)
    assert err.value.translation_key == key
    assert entry.options == {} and entry.runtime_data.scenes == ["scene.a", "scene.b"]


async def test_last_scene_and_no_cycle(hass):
    await setup(hass, scenes=("scene.a",))
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, "remove_scene", scene="scene.a")
    assert err.value.translation_key == "last_scene"
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(DOMAIN, "add_scene", {"entity_id": "scene.a", "scene": "scene.c"}, blocking=True)
    assert err.value.translation_key == "no_cycle_targeted"


async def test_several_cycles_all_or_none(hass):
    first = await setup(hass)
    second = await setup(hass, title="Night", scenes=("scene.a", "scene.c"))
    targets = [SELECT, "select.night_scene"]
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "add_scene", {"entity_id": targets, "scene": "scene.c"}, blocking=True)
    assert first.runtime_data.scenes == ["scene.a", "scene.b"]

    await hass.services.async_call(DOMAIN, "remove_scene", {"entity_id": targets, "scene": "scene.a"}, blocking=True)
    assert first.runtime_data.scenes == ["scene.b"] and second.runtime_data.scenes == ["scene.c"]


async def test_administrators_only(hass, hass_admin_user, hass_read_only_user):
    entry = await setup(hass)
    with pytest.raises(Unauthorized):
        await call(hass, "add_scene", context=Context(user_id=hass_read_only_user.id), scene="scene.c")
    assert entry.runtime_data.scenes == ["scene.a", "scene.b"]
    await call(hass, "add_scene", context=Context(user_id=hass_admin_user.id), scene="scene.c")
    assert entry.runtime_data.scenes == ["scene.a", "scene.b", "scene.c"]

async def test_remove_scene_removes_start_rules(hass):
    entry = await setup(hass, options={
        "name": "Evening", "scenes": ["scene.a", "scene.b"], "start_mode": "time",
        "time_rules": [{"time": "07:00:00", "scene": "scene.a"}, {"time": "20:00:00", "scene": "scene.b"}],
        "illuminance_rules": [{"minimum": 50, "scene": "scene.a"}],
    })
    await call(hass, "remove_scene", scene="scene.a")
    assert entry.options["time_rules"] == [{"time": "20:00:00", "scene": "scene.b"}]
    assert entry.options["illuminance_rules"] == []
