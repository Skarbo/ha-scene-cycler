"""Config and options flows in a real Home Assistant instance."""

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.scene_cycler.const import DOMAIN

SCENES = ["scene.a", "scene.b"]


def suggested(result, key):
    field = next(field for field in result["data_schema"].schema if field == key)
    return (field.description or {}).get("suggested_value")


async def test_user_flow_creates_cycle(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    target = {"area_id": ["bedroom"]}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "  Evening  ", "scenes": SCENES, "start_over_lights": target, "advanced": {"transition": 2}},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Evening"
    assert result["data"] == {
        "name": "Evening", "scenes": SCENES, "start_over_lights": target, "follow_scenes": True, "transition": 2, "off_step": False,
    }
    entry = result["result"]
    assert (entry.version, entry.minor_version) == (1, 4)
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert entry.runtime_data.scenes == SCENES


@pytest.mark.parametrize(
    ("values", "error"),
    [
        ({"name": "   ", "scenes": SCENES}, "name_required"),
        ({"name": "Cycle", "scenes": []}, "invalid_scenes"),
        ({"name": "Cycle", "scenes": ["scene.a", "scene.a"]}, "invalid_scenes"),
    ],
)
async def test_user_flow_errors_keep_input(hass, values, error):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], values)
    assert result["type"] is FlowResultType.FORM and result["errors"] == {"base": error}
    assert result["data_schema"]({})["scenes"] == values["scenes"]


async def setup_entry(hass, data, options=None):
    entry = MockConfigEntry(
        domain=DOMAIN, title=data["name"], data=data, options=options or {}, version=1, minor_version=4,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_options_flow_edits_cycle_and_reloads(hass):
    data = {"name": "Cycle", "scenes": SCENES, "start_over_lights": {"entity_id": ["light.desk"]},
            "follow_scenes": True, "transition": 2}
    entry = await setup_entry(hass, data)
    old_cycle = entry.runtime_data

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "init"
    assert suggested(result, "start_over_lights") == {"entity_id": ["light.desk"]}
    advanced = result["data_schema"].schema[next(key for key in result["data_schema"].schema if key == "advanced")]
    field = next(field for field in advanced.schema.schema if field == "transition")
    assert field.description["suggested_value"] == 2
    assert result["data_schema"]({})["name"] == "Cycle"

    # Clearing the optional fields removes them instead of bringing back the saved values.
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"name": " Renamed ", "scenes": ["scene.b", "scene.a"], "advanced": {"follow_scenes": False}},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.title == "Renamed"
    assert entry.options == {"name": "Renamed", "scenes": ["scene.b", "scene.a"], "follow_scenes": False, "off_step": False}
    assert entry.data == data
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert entry.runtime_data is not old_cycle
    assert entry.runtime_data.scenes == ["scene.b", "scene.a"]


async def test_options_flow_starts_from_options_and_reports_errors(hass):
    entry = await setup_entry(
        hass, {"name": "Cycle", "scenes": SCENES}, {"name": "Edited", "scenes": ["scene.c"], "transition": 1.5},
    )
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["data_schema"]({})["scenes"] == ["scene.c"]
    advanced = result["data_schema"].schema[next(key for key in result["data_schema"].schema if key == "advanced")]
    field = next(field for field in advanced.schema.schema if field == "transition")
    assert field.description["suggested_value"] == 1.5
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"name": "Edited", "scenes": []})
    assert result["type"] is FlowResultType.FORM and result["errors"] == {"base": "invalid_scenes"}
    assert entry.options["scenes"] == ["scene.c"]

async def test_time_rules_flow_and_scene_removal(hass):
    entry = await setup_entry(hass, {"name": "Cycle", "scenes": SCENES})
    result = await hass.config_entries.options.async_init(entry.entry_id)
    flow = result["flow_id"]
    result = await hass.config_entries.options.async_configure(flow, {"name": "Cycle", "scenes": SCENES, "start_mode": "time"})
    assert result["step_id"] == "rules"
    result = await hass.config_entries.options.async_configure(flow, {"next_step_id": "add_rule"})
    assert result["step_id"] == "add_rule"
    result = await hass.config_entries.options.async_configure(flow, {"time": "07:00:00", "scene": "scene.b"})
    assert result["step_id"] == "rules"
    result = await hass.config_entries.options.async_configure(flow, {"next_step_id": "add_rule"})
    result = await hass.config_entries.options.async_configure(flow, {"time": "07:00:00", "scene": "scene.a"})
    assert result["errors"] == {"base": "duplicate_rule"}
    result = await hass.config_entries.options.async_configure(flow, {"time": "20:00:00", "scene": "scene.a"})
    result = await hass.config_entries.options.async_configure(flow, {"next_step_id": "finish_rules"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert len(entry.options["time_rules"]) == 2
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"name": "Cycle", "scenes": ["scene.a"], "start_mode": "time"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "finish_rules"})
    assert entry.options["time_rules"] == [{"time": "20:00:00", "scene": "scene.a"}]


async def test_sun_rules_flow(hass):
    entry = await setup_entry(hass, {"name": "Cycle", "scenes": SCENES})
    result = await hass.config_entries.options.async_init(entry.entry_id)
    flow = result["flow_id"]
    await hass.config_entries.options.async_configure(flow, {"name": "Cycle", "scenes": SCENES, "start_mode": "sun"})
    result = await hass.config_entries.options.async_configure(flow, {"next_step_id": "add_rule"})
    assert result["step_id"] == "add_sun_rule"
    await hass.config_entries.options.async_configure(flow, {"minimum": -6, "scene": "scene.b"})
    await hass.config_entries.options.async_configure(flow, {"next_step_id": "edit_rule"})
    result = await hass.config_entries.options.async_configure(flow, {"rule": "0"})
    assert result["step_id"] == "edit_sun_rule_details"
    await hass.config_entries.options.async_configure(flow, {"minimum": -6, "scene": "scene.b"})
    result = await hass.config_entries.options.async_configure(flow, {"next_step_id": "finish_rules"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["sun_rules"] == [{"minimum": -6, "scene": "scene.b"}]


async def test_illuminance_rules_flow(hass):
    entry = await setup_entry(hass, {"name": "Cycle", "scenes": SCENES})
    result = await hass.config_entries.options.async_init(entry.entry_id)
    flow = result["flow_id"]
    result = await hass.config_entries.options.async_configure(flow, {"name": "Cycle", "scenes": SCENES, "start_mode": "illuminance"})
    result = await hass.config_entries.options.async_configure(flow, {"next_step_id": "add_rule"})
    result = await hass.config_entries.options.async_configure(flow, {"minimum": 50, "scene": "scene.b"})
    result = await hass.config_entries.options.async_configure(flow, {"next_step_id": "sensor"})
    assert result["step_id"] == "sensor"
    result = await hass.config_entries.options.async_configure(flow, {"illuminance_sensor": "sensor.lux"})
    result = await hass.config_entries.options.async_configure(flow, {"next_step_id": "finish_rules"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["illuminance_rules"] == [{"minimum": 50, "scene": "scene.b"}]


async def test_creation_with_time_rules_uses_scene_names(hass):
    hass.states.async_set("scene.a", "unknown", {"friendly_name": "Night"})
    hass.states.async_set("scene.b", "unknown", {"friendly_name": "Relax"})
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    flow = result["flow_id"]
    result = await hass.config_entries.flow.async_configure(flow, {
        "name": "Cycle", "scenes": SCENES, "start_mode": "time", "illuminance_sensor": "sensor.lux",
    })
    assert result["step_id"] == "rules"
    result = await hass.config_entries.flow.async_configure(flow, {"next_step_id": "add_rule"})
    choices = result["data_schema"].schema[next(key for key in result["data_schema"].schema if key == "scene")]
    assert choices.container == {"scene.a": "Night", "scene.b": "Relax"}
    result = await hass.config_entries.flow.async_configure(flow, {"time": "07:00:00", "scene": "scene.b"})
    assert "Relax" in result["description_placeholders"]["rules"]
    assert "07:00" in result["description_placeholders"]["rules"]
    assert "Until 07:00" in result["description_placeholders"]["rules"]
    result = await hass.config_entries.flow.async_configure(flow, {"next_step_id": "add_rule"})
    result = await hass.config_entries.flow.async_configure(flow, {"time": "20:00:00", "scene": "scene.a"})
    assert "Until 20:00" in result["description_placeholders"]["rules"]
    assert "Until 07:00" in result["description_placeholders"]["rules"]
    result = await hass.config_entries.flow.async_configure(flow, {"next_step_id": "finish_rules"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["time_rules"] == [
        {"time": "07:00:00", "scene": "scene.b"}, {"time": "20:00:00", "scene": "scene.a"},
    ]
    assert result["data"]["illuminance_sensor"] == "sensor.lux"


async def test_creation_illuminance_sensor_optional(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    flow = result["flow_id"]
    result = await hass.config_entries.flow.async_configure(flow, {"name": "Cycle", "scenes": SCENES, "start_mode": "illuminance"})
    result = await hass.config_entries.flow.async_configure(flow, {"next_step_id": "add_rule"})
    result = await hass.config_entries.flow.async_configure(flow, {"minimum": 50, "scene": "scene.b"})
    result = await hass.config_entries.flow.async_configure(flow, {"next_step_id": "finish_rules"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert "illuminance_sensor" not in result["data"]


async def test_edit_rule_preserves_rule_on_duplicate_and_saves_change(hass):
    entry = await setup_entry(hass, {"name": "Cycle", "scenes": SCENES}, {
        "name": "Cycle", "scenes": SCENES, "start_mode": "time",
        "time_rules": [{"time": "07:00:00", "scene": "scene.a"}, {"time": "20:00:00", "scene": "scene.b"}],
    })
    result = await hass.config_entries.options.async_init(entry.entry_id)
    flow = result["flow_id"]
    await hass.config_entries.options.async_configure(flow, {"name": "Cycle", "scenes": SCENES, "start_mode": "time"})
    result = await hass.config_entries.options.async_configure(flow, {"next_step_id": "edit_rule"})
    result = await hass.config_entries.options.async_configure(flow, {"rule": "0"})
    assert result["step_id"] == "edit_rule_details"
    result = await hass.config_entries.options.async_configure(flow, {"time": "20:00:00", "scene": "scene.a"})
    assert result["errors"] == {"base": "duplicate_rule"}
    result = await hass.config_entries.options.async_configure(flow, {"time": "08:00:00", "scene": "scene.b"})
    assert result["step_id"] == "rules"
    await hass.config_entries.options.async_configure(flow, {"next_step_id": "finish_rules"})
    assert entry.options["time_rules"] == [
        {"time": "08:00:00", "scene": "scene.b"}, {"time": "20:00:00", "scene": "scene.b"},
    ]


async def test_collapsed_advanced_preserves_follow_setting(hass):
    entry = await setup_entry(hass, {"name": "Cycle", "scenes": SCENES, "follow_scenes": False, "transition": 2})
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"name": "Cycle", "scenes": SCENES})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["follow_scenes"] is False
    assert entry.options["transition"] == 2
