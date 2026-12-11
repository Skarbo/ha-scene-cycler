"""Select entity showing a cycle's current scene; choosing a scene jumps to it."""

from homeassistant.components.select import SelectEntity
from homeassistant.const import ATTR_FRIENDLY_NAME
from homeassistant.core import callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.event import async_track_state_change_event

from .const import DOMAIN
from .cycle import OFF_STEP, scene_labels
from .entity import SceneCycleEntity, resolve_lights


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([SceneCycleSelect(entry)])


class SceneCycleSelect(SceneCycleEntity, SelectEntity):
    """Options are scene friendly names in cycle order, mapped back to entity IDs."""

    _attr_name = None  # Main feature: entity takes the device (cycle) name.
    _attr_icon = "mdi:palette"

    def __init__(self, entry):
        super().__init__(entry, "scene")

    def _labels(self):
        def name(entity_id):
            state = self.hass.states.get(entity_id)
            return state.attributes.get(ATTR_FRIENDLY_NAME) if state is not None else None
        return scene_labels(self.cycle.scenes, name)

    async def async_added_to_hass(self):
        await super().async_added_to_hass()

        @callback
        def scene_changed(event):
            # Friendly-name changes, and scenes appearing or disappearing, change the labels.
            self.async_write_ha_state()

        self.async_on_remove(async_track_state_change_event(self.hass, self.cycle.scenes, scene_changed))

    @property
    def options(self):
        return list(self._labels().values())

    @property
    def current_option(self):
        return self._labels().get(self.cycle.last_scene)

    @property
    def extra_state_attributes(self):
        current = self.cycle.last_scene if self.cycle.last_scene in self.cycle.scenes else None
        values = self._entry.options or self._entry.data
        return {
            "scene_entity_ids": list(self.cycle.scenes), "scene_entity_id": current,
            "off_step_active": self.cycle.last_scene == OFF_STEP,
            "starting_scene": {
                "start_mode": values.get("start_mode", "default"),
                "illuminance_sensor": values.get("illuminance_sensor", ""),
                "time_rules": values.get("time_rules", []),
                "illuminance_rules": values.get("illuminance_rules", []),
                "sun_rules": values.get("sun_rules", []),
            },
        }

    async def async_next_scene(self, transition=None, turn_off_on_idle=False, idle_minutes=5, start_over_lights=None,
                               ignore_starting_scene=False):
        await self._async_step("next_scene", transition, idle_minutes if turn_off_on_idle else None, start_over_lights, ignore_starting_scene)

    async def async_previous_scene(self, transition=None, turn_off_on_idle=False, idle_minutes=5, start_over_lights=None,
                                   ignore_starting_scene=False):
        await self._async_step("previous_scene", transition, idle_minutes if turn_off_on_idle else None, start_over_lights, ignore_starting_scene)

    async def _async_step(self, method, transition, turn_off_after, start_over_lights, ignore_starting_scene):
        context = self._context
        values = self._entry.options or self._entry.data

        async def turn_off(lights, transition):
            data = {"entity_id": lights}
            if transition is None:
                transition = values.get("transition")
            if transition is not None:
                data["transition"] = transition
            await self.hass.services.async_call("light", "turn_off", data, blocking=True, context=context)

        await self._run(getattr(self.cycle, method)(
            transition, turn_off_after=turn_off_after,
            start_over_lights=resolve_lights(self.hass, start_over_lights) if start_over_lights is not None else None,
            ignore_starting_scene=ignore_starting_scene, turn_off=turn_off,
        ))

    async def async_go_to_scene(self, scene, transition=None):
        await self._run(self.cycle.go_to_scene(scene, transition))

    async def async_select_option(self, option):
        scene = next((scene for scene, label in self._labels().items() if label == option), None)
        if scene is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="option_not_found",
                translation_placeholders={"option": option, "cycle": self._entry.title},
            )
        try:
            await self._run(self.cycle.go_to_scene(scene))
        finally:
            # A failure leaves the position unchanged; show it again.
            self.async_write_ha_state()
