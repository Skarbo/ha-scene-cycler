"""Shared base for a cycle's entities, grouped under one device per cycle."""

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.target import TargetSelection, async_extract_referenced_entity_ids

from .const import DOMAIN
from .cycle import NoControlledLights, SceneMissing, SceneNotInCycle

# Cycle errors caused by the caller or the cycle's configuration, and their translation keys.
VALIDATION_ERRORS = ((SceneNotInCycle, "scene_not_in_cycle"), (SceneMissing, "scene_missing"))


def device_info(entry):
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)}, name=entry.title, manufacturer="Scene Cycler",
        entry_type=DeviceEntryType.SERVICE,
    )


def resolve_lights(hass, target):
    """Resolve a light target at action time; never include other entity domains."""
    if not target:
        return []
    selected = async_extract_referenced_entity_ids(hass, TargetSelection(target))
    return sorted(entity_id for entity_id in selected.referenced | selected.indirectly_referenced
                  if entity_id.startswith("light."))


class SceneCycleEntity(Entity):
    """Entity on the cycle's device that rewrites its state when the cycle changes."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry, key=None):
        self._entry = entry
        self._attr_unique_id = entry.entry_id if key is None else f"{entry.entry_id}_{key}"
        self._attr_device_info = device_info(entry)

    @property
    def cycle(self):
        return self._entry.runtime_data

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self.cycle.add_listener(self.async_write_ha_state))

    async def _run(self, action):
        """Await a cycle action; raise its errors once, as translated Home Assistant errors."""
        try:
            return await action
        except HomeAssistantError:
            raise
        except Exception as err:
            cycle = self._entry.title
            if isinstance(err, NoControlledLights):
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="no_controlled_lights",
                    translation_placeholders={"cycle": cycle},
                ) from err
            for error, key in VALIDATION_ERRORS:
                if isinstance(err, error):
                    raise ServiceValidationError(
                        translation_domain=DOMAIN, translation_key=key,
                        translation_placeholders={"scene": err.scene, "cycle": cycle},
                    ) from err
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="activation_failed",
                translation_placeholders={"cycle": cycle, "error": str(err) or type(err).__name__},
            ) from err
