"""Config entry migrations 1.1 → 1.4."""

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.scene_cycler.const import DOMAIN

DATA = {"name": "Cycle", "scenes": ["scene.a", "scene.b"]}


def add_entry(hass, minor_version, data=None, options=None, version=1):
    entry = MockConfigEntry(
        domain=DOMAIN, title="Cycle", data=data or DATA, options=options or {},
        version=version, minor_version=minor_version,
    )
    entry.add_to_hass(hass)
    return entry


def cycle_device(hass, entry):
    (device,) = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert device.identifiers == {(DOMAIN, entry.entry_id)}
    return device


async def setup(hass, entry):
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def register(hass, entry, domain, unique_id, area_id=None):
    entities = er.async_get(hass)
    item = entities.async_get_or_create(domain, DOMAIN, unique_id, config_entry=entry)
    if area_id:
        item = entities.async_update_entity(item.entity_id, area_id=area_id)
    return item.entity_id


async def test_1_1_moves_switch_area_to_device_and_removes_old_entities(hass):
    area = ar.async_get(hass).async_create("Bedroom")
    entry = add_entry(hass, 1)
    switch = register(hass, entry, "switch", entry.entry_id, area.id)
    next_button = register(hass, entry, "button", f"{entry.entry_id}_next")
    await setup(hass, entry)

    assert entry.state is ConfigEntryState.LOADED
    assert (entry.version, entry.minor_version) == (1, 4)
    device = cycle_device(hass, entry)
    assert device.area_id == area.id
    entities = er.async_get(hass)
    assert entities.async_get(switch) is None and entities.async_get(next_button) is None
    select = entities.async_get_entity_id("select", DOMAIN, f"{entry.entry_id}_scene")
    assert entities.async_get(select).device_id == device.id
    assert entry.data == DATA


async def test_1_1_takes_area_from_old_button_and_keeps_device_area(hass):
    areas = ar.async_get(hass)
    old, kept = areas.async_create("Old"), areas.async_create("Kept")
    entry = add_entry(hass, 1)
    devices = dr.async_get(hass)
    device = devices.async_get_or_create(config_entry_id=entry.entry_id, identifiers={(DOMAIN, entry.entry_id)})
    devices.async_update_device(device.id, area_id=kept.id)
    button = register(hass, entry, "button", entry.entry_id, old.id)
    await setup(hass, entry)

    assert entry.minor_version == 4
    assert devices.async_get(device.id).area_id == kept.id
    assert er.async_get(hass).async_get(button) is None


async def test_1_1_without_area_creates_no_area(hass):
    entry = add_entry(hass, 1)
    register(hass, entry, "switch", entry.entry_id)
    await setup(hass, entry)
    device = cycle_device(hass, entry)
    assert entry.minor_version == 4 and device.area_id is None


async def test_1_2_removes_switch_and_buttons_keeps_select(hass):
    entry = add_entry(hass, 2)
    removed = [
        register(hass, entry, "switch", entry.entry_id),
        register(hass, entry, "button", f"{entry.entry_id}_next"),
        register(hass, entry, "button", f"{entry.entry_id}_previous"),
    ]
    select = register(hass, entry, "select", f"{entry.entry_id}_scene")
    await setup(hass, entry)

    entities = er.async_get(hass)
    assert entry.minor_version == 4
    assert all(entities.async_get(entity_id) is None for entity_id in removed)
    assert entities.async_get(select) is not None
    assert hass.states.get(select) is not None


async def test_1_3_moves_reset_light_in_data_and_options(hass):
    entry = add_entry(
        hass, 3, {**DATA, "reset_light": "light.desk"}, {**DATA, "reset_light": "light.lamp", "transition": 1},
    )
    await setup(hass, entry)

    assert entry.state is ConfigEntryState.LOADED and entry.minor_version == 4
    assert entry.data == {**DATA, "start_over_lights": {"entity_id": ["light.desk"]}}
    assert entry.options == {**DATA, "start_over_lights": {"entity_id": ["light.lamp"]}, "transition": 1}


async def test_1_3_keeps_existing_target_and_empty_options(hass):
    target = {"area_id": ["bedroom"]}
    entry = add_entry(hass, 3, {**DATA, "reset_light": "light.desk", "start_over_lights": target})
    await setup(hass, entry)
    assert entry.data == {**DATA, "start_over_lights": target}
    assert entry.options == {}


async def test_1_4_is_left_alone(hass):
    entry = add_entry(hass, 4, {**DATA, "reset_light": "light.desk"})
    await setup(hass, entry)
    assert entry.state is ConfigEntryState.LOADED and entry.data == {**DATA, "reset_light": "light.desk"}


async def test_unknown_major_version_fails(hass):
    entry = add_entry(hass, 1, version=2)
    await setup(hass, entry)
    assert entry.state is ConfigEntryState.MIGRATION_ERROR
