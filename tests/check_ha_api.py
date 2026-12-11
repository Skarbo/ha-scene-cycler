"""Smoke-check the integration against the running container's installed HA APIs.

This loads source in memory in a separate Python process; it does not install the
integration or modify Home Assistant configuration.
"""
import json
import os
from pathlib import Path
import subprocess

root = Path(__file__).resolve().parents[1] / "custom_components" / "scene_cycler"
source = {name: (root / f"{name}.py").read_text() for name in ("const", "cycle", "entity", "card", "config_flow", "select", "manage", "__init__")}
source["card_js"] = (root / "frontend" / "scene-cycler-card.js").read_text()
source["strings"] = (root / "strings.json").read_text()
source["en"] = (root / "translations" / "en.json").read_text()
source["services"] = (root / "services.yaml").read_text()
source["blueprint"] = (root.parents[1] / "blueprints" / "automation" / "scene_cycler" / "remote.yaml").read_text()
script = '''
import asyncio, json, sys, types
sources = json.load(sys.stdin)
pkg = types.ModuleType("scene_cycler")
pkg.__path__ = []
sys.modules[pkg.__name__] = pkg
for name in ("const", "cycle", "entity", "card", "config_flow", "select", "manage"):
    mod = types.ModuleType("scene_cycler." + name)
    mod.__package__ = "scene_cycler"
    mod.__file__ = "/nonexistent/scene_cycler/" + name + ".py"
    sys.modules[mod.__name__] = mod
    exec(compile(sources[name], name + ".py", "exec"), mod.__dict__)
exec(compile(sources["__init__"], "__init__.py", "exec"), pkg.__dict__)
flow = sys.modules["scene_cycler.config_flow"]
data = flow._schema()({"name": "Test", "scenes": ["scene.first", "scene.second"]})
assert data["scenes"] == ["scene.first", "scene.second"]
assert flow._errors(data) == {}
assert flow._errors({"name": "Test", "scenes": []})
target = {"area_id": ["living_room"], "entity_id": ["light.desk"]}
data = flow._schema()({"name": "Test", "scenes": ["scene.first"], "start_over_lights": target})
assert data["start_over_lights"] == target, data
assert "start_over_lights" not in flow._schema()({"name": "Test", "scenes": ["scene.first"]})
saved = flow._schema({"name": "Test", "scenes": ["scene.first"], "start_over_lights": target, "transition": 2})
assert "start_over_lights" not in saved({"name": "Test", "scenes": ["scene.first"]})  # cleared in the form
suggested = {str(key): key.description for key in saved.schema}
assert suggested["start_over_lights"] == {"suggested_value": target}, suggested
advanced = saved.schema[next(key for key in saved.schema if key == "advanced")]
assert advanced.options == {"collapsed": True}
assert {str(key): key.description for key in advanced.schema.schema}["transition"] == {"suggested_value": 2}
assert suggested["name"] is None
assert "reset_light" not in str(flow._schema().schema)
from homeassistant.helpers.selector import TargetSelector
field = next(key for key in flow._schema().schema if key == "start_over_lights")
assert isinstance(flow._schema().schema[field], TargetSelector)
assert flow._schema().schema[field].config["entity"] == [{"domain": ["light"]}], flow._schema().schema[field].config
migrate = pkg.migrate_reset_light
assert migrate({"name": "A", "scenes": ["scene.a"], "reset_light": "light.desk"}) == {"name": "A", "scenes": ["scene.a"], "start_over_lights": {"entity_id": ["light.desk"]}}
assert migrate({"name": "A", "scenes": ["scene.a"]}) == {"name": "A", "scenes": ["scene.a"]}
assert migrate({}) == {}
assert migrate({"reset_light": "light.old", "start_over_lights": target}) == {"start_over_lights": target}
import voluptuous as vol
from homeassistant.helpers import config_validation as cv
go_to = cv.make_entity_service_schema(pkg.GO_TO_SCENE_SCHEMA)
assert go_to({"entity_id": "select.a", "scene": "Scene.Evening"}) == {"entity_id": ["select.a"], "scene": "scene.evening"}
assert go_to({"area_id": "bedroom", "scene": "scene.evening"})["area_id"] == ["bedroom"]
assert cv.make_entity_service_schema({})({"label_id": "x"}) == {"label_id": ["x"]}
assert [s for s, _, _ in pkg.ENTITY_SERVICES] == ["next_scene", "previous_scene", "go_to_scene"]
assert go_to({"entity_id": "select.a", "scene": "scene.a", "transition": "2.5"})["transition"] == 2.5
for service, schema, _ in pkg.ENTITY_SERVICES:
    action = cv.make_entity_service_schema(schema)
    base = {"entity_id": "select.a", "scene": "scene.a"} if any(str(key) == "scene" for key in schema) else {"entity_id": "select.a"}
    assert action({**base, "transition": 3})["transition"] == 3.0
    assert action({**base, "transition": 99999})["transition"] == 6553
    assert "transition" not in action(base)
    if service in ("next_scene", "previous_scene"):
        assert action(base)["turn_off_on_idle"] is False
        assert action(base)["idle_minutes"] == 5
    try:
        action({**base, "transition": "slow"})
    except vol.Invalid:
        pass
    else:
        raise AssertionError("accepted transition 'slow'")
select_cls = sys.modules["scene_cycler.select"].SceneCycleSelect
assert all(hasattr(select_cls, method) for _, _, method in pkg.ENTITY_SERVICES)
for bad in ({"entity_id": "select.a"}, {"entity_id": "select.a", "scene": "not an entity"}, {"entity_id": "select.a", "cycle": "id", "scene": "scene.a"}):
    try:
        go_to(bad)
    except Exception:
        pass
    else:
        raise AssertionError(f"go_to_scene accepted {bad}")
assert pkg.PLATFORMS == ["select"]
from homeassistant.core import State
def st(value):
    return State("scene.a", value)
t1, t2 = "2026-12-08T10:00:00+00:00", "2026-12-08T11:00:00+00:00"
assert pkg.activation_time(st(t1)).hour == 10 and pkg.activation_time(st("unknown")) is None and pkg.activation_time(None) is None
assert pkg.external_activation(st(t1), st(t2))
assert pkg.external_activation(st("unknown"), st(t2))  # first activation ever
for old, new in ((None, st(t1)), (st("unavailable"), st(t1)), (st(t1), st(t1)), (st(t1), st("unavailable")), (st(t1), None)):
    assert not pkg.external_activation(old, new), (old, new)
assert flow._flatten(flow._schema()({"name": "Test", "scenes": ["scene.first"]}))["follow_scenes"] is True
assert flow._schema({"follow_scenes": False})({"name": "Test", "scenes": ["scene.first"], "advanced": {}})["advanced"]["follow_scenes"] is False
assert sys.modules["scene_cycler.config_flow"].SceneCyclerConfigFlow.MINOR_VERSION == 4
assert "advanced" not in flow._schema()({"name": "Test", "scenes": ["scene.first"]})
assert flow._flatten(flow._schema()({"name": "Test", "scenes": ["scene.first"], "advanced": {"transition": 1.5}}))["transition"] == 1.5
assert "transition" not in flow._flatten(flow._schema({"transition": 2})({"name": "Test", "scenes": ["scene.first"]}))
assert flow._schema({"transition": 0})({"name": "Test", "scenes": ["scene.first"], "advanced": {"transition": 0}})["advanced"]["transition"] == 0
strings = json.loads(sources["strings"])
assert strings == json.loads(sources["en"])
assert set(strings["exceptions"]) == {"scene_not_in_cycle", "scene_missing", "option_not_found", "activation_failed", "scene_already_in_cycle", "last_scene", "scene_not_found", "no_cycle_targeted", "no_controlled_lights", "invalid_rules", "invalid_sensor", "rule_scene_not_in_cycle"}
from homeassistant.util.yaml import parse_yaml
services = parse_yaml(sources["services"])
manage = sys.modules["scene_cycler.manage"]
for name, fields, _ in manage.SERVICES:
    action = cv.make_entity_service_schema(fields)
    assert set(services[name]["fields"]) == set(strings["services"][name]["fields"]) == {str(key) for key in fields}, name
    extra = {"position": "2"} if "position" in services[name]["fields"] else {}
    data = action({"entity_id": "select.a", "scene": "Scene.Evening", **extra})
    assert data["scene"] == "scene.evening" and data.get("position", 2) == 2, data
    bad_values = [{"entity_id": "select.a", "scene": "light.desk"}]
    bad_values.append({"entity_id": "select.a", "scene": "scene.a", "position": 0 if extra else 1})
    for bad in bad_values:
        try:
            action(bad)
        except vol.Invalid:
            pass
        else:
            raise AssertionError(f"{name} accepted {bad}")
for _, key in manage.ERRORS:
    assert key in strings["exceptions"], key
assert "{scenes}" in strings["issues"]["missing_scenes"]["description"]
for step in (strings["config"]["step"]["user"], strings["options"]["step"]["init"]):
    advanced = step["sections"]["advanced"]
    assert "transition" in advanced["data"] and "transition" in advanced["data_description"]
from homeassistant.util.yaml import parse_yaml
services = parse_yaml(sources["services"])
for service, schema, _ in pkg.ENTITY_SERVICES:
    assert set(services[service]["fields"]) == {str(key) for key in schema}
    assert set(strings["services"][service]["fields"]) == set(services[service]["fields"])
for name in ("next_scene", "previous_scene", "go_to_scene"):
    assert "transition" in services[name]["fields"] and "transition" in strings["services"][name]["fields"], name
from homeassistant.components.blueprint.models import Blueprint
from homeassistant.components.blueprint.schemas import BLUEPRINT_SCHEMA
blueprint = Blueprint(parse_yaml(sources["blueprint"]), expected_domain="automation", schema=BLUEPRINT_SCHEMA)
assert set(blueprint.inputs) == {"cycle", "press", "long_press", "double_press"}, blueprint.inputs
from homeassistant.const import ATTR_FRIENDLY_NAME
from homeassistant.exceptions import HomeAssistantError
entry = types.SimpleNamespace(entry_id="entry-id", title="Test cycle", runtime_data=None, options={}, data={})
select = sys.modules["scene_cycler.select"].SceneCycleSelect(entry)
assert select.unique_id == "entry-id_scene" and select.name is None and select.has_entity_name
assert select.device_info["identifiers"] == {("scene_cycler", "entry-id")} and select.device_info["name"] == "Test cycle"
cycle_mod = sys.modules["scene_cycler.cycle"]
from homeassistant.exceptions import ServiceValidationError
class FakeCycle:
    scenes = ["scene.a", "scene.b", "scene.c"]
    last_scene = "scene.b"
    calls = []
    async def next_scene(self, transition=None, **kwargs):
        self.calls.append(("next", transition))
    async def previous_scene(self, transition=None, **kwargs):
        raise ValueError("boom")
    async def go_to_scene(self, scene, transition=None):
        if scene == "scene.a":
            raise RuntimeError("boom")
        if scene == "scene.x":
            raise cycle_mod.SceneNotInCycle(scene)
        if scene == "scene.gone":
            raise cycle_mod.SceneMissing(scene)
        self.calls.append(scene if transition is None else (scene, transition))
cycle = FakeCycle()
entry.runtime_data = cycle
names = {"scene.a": "Cosy", "scene.b": "Cosy", "scene.c": "Bright"}
states = types.SimpleNamespace(get=lambda e: types.SimpleNamespace(attributes={ATTR_FRIENDLY_NAME: names[e]}) if e in names else None)
hass = types.SimpleNamespace(data={}, states=states)
select.hass = hass
select.async_write_ha_state = lambda: None
assert select.options == ["Cosy (scene.a)", "Cosy (scene.b)", "Bright"]
assert select.current_option == "Cosy (scene.b)"
assert select.extra_state_attributes == {
    "scene_entity_ids": cycle.scenes, "scene_entity_id": "scene.b", "off_step_active": False,
    "starting_scene": {"start_mode": "default", "illuminance_sensor": "", "time_rules": [], "illuminance_rules": [], "sun_rules": []},
}
asyncio.run(select.async_select_option("Bright"))
assert cycle.calls == ["scene.c"]
asyncio.run(select.async_next_scene())
asyncio.run(select.async_next_scene(transition=2.0))
asyncio.run(select.async_go_to_scene("scene.b"))
asyncio.run(select.async_go_to_scene("scene.b", transition=0.0))
assert cycle.calls == ["scene.c", ("next", None), ("next", 2.0), "scene.b", ("scene.b", 0.0)], cycle.calls
def raised(coro):
    try:
        asyncio.run(coro)
    except HomeAssistantError as err:
        return err
    raise AssertionError("expected HomeAssistantError")
for coro, validation, key, placeholders in (
    (select.async_previous_scene(), False, "activation_failed", {"cycle": "Test cycle", "error": "boom"}),
    (select.async_select_option("Cosy (scene.a)"), False, "activation_failed", {"cycle": "Test cycle", "error": "boom"}),
    (select.async_go_to_scene("scene.x"), True, "scene_not_in_cycle", {"scene": "scene.x", "cycle": "Test cycle"}),
    (select.async_go_to_scene("scene.gone"), True, "scene_missing", {"scene": "scene.gone", "cycle": "Test cycle"}),
    (select.async_select_option("Nope"), True, "option_not_found", {"option": "Nope", "cycle": "Test cycle"}),
):
    err = raised(coro)
    assert isinstance(err, ServiceValidationError) == validation, (key, type(err))
    assert (err.translation_domain, err.translation_key, err.translation_placeholders) == ("scene_cycler", key, placeholders), (key, err.translation_key, err.translation_placeholders)
    assert key in strings["exceptions"]
    message = strings["exceptions"][key]["message"].format(**placeholders)
    assert message.count("Scene Cycler could not") == 0 and message.count(":") <= 1, message
assert select.translation_key is None
import hashlib, pathlib, tempfile
card = sys.modules["scene_cycler.card"]
js = pathlib.Path(tempfile.mkdtemp()) / "scene-cycler-card.js"
js.write_text(sources["card_js"])
card.CARD_FILE = js
version = card.card_version(js)
assert version == hashlib.sha256(js.read_bytes()).hexdigest()[:12]
registered = {}
class FakeHttp:
    async def async_register_static_paths(self, configs):
        registered["paths"] = [(c.url_path, c.path, c.cache_headers) for c in configs]
async def executor(fn, *args):
    return fn(*args)
card.add_extra_js_url = lambda hass, url: registered.setdefault("js", url)
asyncio.run(card.async_register_card(types.SimpleNamespace(http=FakeHttp(), async_add_executor_job=executor)))
assert registered == {"paths": [("/scene_cycler/scene-cycler-card.js", str(js), True)], "js": f"/scene_cycler/scene-cycler-card.js?v={version}"}
js.write_text(sources["card_js"] + "\\n// changed")
assert card.card_version(js) != version
print("Home Assistant flow, start-over target, follow and transition options, translated errors, blueprint, migration helper, entity action schemas, activation detection, select entity, scene list actions and card registration loaded and validated")
'''
settings_path = Path(os.environ.get("SCENE_CYCLER_HA_SETTINGS", "~/.config/homeassistant/scene-cycler-test.json")).expanduser()
settings = json.loads(settings_path.read_text()) if settings_path.exists() else {}
container = settings.get("container", "homeassistant")
subprocess.run(["docker", "exec", "-i", container, "python", "-c", script], input=json.dumps(source), text=True, check=True)
