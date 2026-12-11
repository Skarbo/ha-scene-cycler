# Advanced configuration

[Back to README](../README.md)

### Choose a mode

| Mode | Starting behavior |
| --- | --- |
| **Scene cycle** | Next starts with the first scene when the position is unknown or the controlled lights are off. Previous starts with the last scene when the position is unknown and ignores controlled lights. |
| **Time-based** | Next and Previous start with the scene for the current time slot when the position is unknown or the controlled lights are off. |
| **Illuminance-based** | Next and Previous start with the scene for the current sensor reading when the position is unknown or the controlled lights are off. |

Once a cycle has a known position and the start-over condition no longer applies, Previous and Next follow the scene order and wrap at either end. Choosing a scene directly jumps to it and continues from there. Changing time, illuminance or sun elevation alone never activates a scene.

**Lights to control** accepts lights, devices, areas and labels. The cycle starts over when at least one selected light reports on/off and none reports on. Missing, unknown and unavailable lights are ignored. If all selected lights are unavailable, their state does not trigger a restart.

### Time rules

Set a start time and scene for each slot. Each slot lasts until the next start time, including overnight. For example:

| From | Until | Scene |
| --- | --- | --- |
| 07:00 | 20:00 | Energize |
| 20:00 | 23:00 | Relax |
| 23:00 | 07:00 | Nightlight |

Times use Home Assistant’s local time zone. The integration shows each start time and its next “Until” time. Use **Edit rule** or **Remove rule** to change existing rules.

### Illuminance rules

Choose a sensor measured in lux (`lx`). Each rule sets a minimum reading; the highest minimum at or below the reading wins.

| Minimum | Example scene | Applies when |
| --- | --- | --- |
| 0 lx | Nightlight | Below 50 lx |
| 50 lx | Relax | From 50 lx to below 300 lx |
| 300 lx | Energize | 300 lx and above |

If the reading is invalid, unavailable or below every minimum, the first scene is used. An empty rule list also uses the first scene. Removing a scene from the cycle removes its time and illuminance rules.

### Sun elevation rules

Choose **Sun elevation-based** and set minimum elevations in degrees from −90 to 90. The highest minimum at or below the current `sun.sun` elevation selects the starting scene. For example, −6° can select Night and 20° can select Day.

When the sun entity or elevation is unavailable, invalid, or below every minimum, the first scene is used. An empty rule list also uses the first scene. Removing a scene removes its sun rules. Elevation changes alone do not activate a scene.

### Off-step

Enable **Turn lights off after last scene** and select **Lights to control**. Next turns those lights off after the last scene. The following Next starts the cycle again, using its starting-scene rules. Previous from the off-step returns to the last scene. The card shows Off; the select entity has an unknown state because Off is not a scene. An action can override the lights and transition; if no lights resolve, the action fails without changing position.

### Advanced settings

**Follow scenes turned on elsewhere** is enabled by default. When another control activates a scene in the cycle, the next press continues from it. Each cycle has a select entity, named after the cycle, showing its current scene. Choosing an option jumps to that scene.

**Transition** sets the fade time in seconds for devices that support it. Individual actions can override it.

<img src="images/setup-advanced.png" alt="Expanded Advanced section with scene following and transition controls" width="480">

### One button for scenes and off

Add the **Next scene** action to your button automation and enable **Turn off on idle press**. **Idle time** is an action option with a default of `5` minutes. Use **Lights to control** in the integration, or **Lights to control (override)** on the action, to choose what this button turns off.

| When you press | Result with idle-off enabled |
| --- | --- |
| Controlled lights are off | Use the normal lights-off behavior for the chosen direction and mode, or direct stepping if Ignore starting scene is enabled. |
| A Next/Previous action succeeded less than five minutes ago | Cycle to the next or previous scene. |
| At least one controlled light is on and the last successful Next/Previous was five minutes ago or longer | Turn off selected lights reporting on; keep the scene position. |
| Controlled lights are on and the cycle has no recorded Next/Previous activity | Turn them off. |

The interval is checked **only when the button action runs**. It never schedules an automatic turn-off. Idle-off is disabled by default. Leave **Turn off on idle press** disabled to keep ordinary cycling. **Idle time** defaults to five minutes, giving time for repeated scene presses before a later press means off. Set a different positive interval on each action if needed.

Next and Previous share the last successful action time per cycle, including calls from dashboards and other automations. A successful off press also counts as activity. Activity survives reloads and restarts. Direct scene selection and following scenes activated elsewhere do not reset this interval; failed actions do not count.

```yaml
action: scene_cycler.next_scene
target:
  entity_id: select.living_room_scenes
data:
  turn_off_on_idle: true
  idle_minutes: 5
  start_over_lights:
    area_id: living_room
```

Use your cycle’s select entity and your area ID. Omit `start_over_lights` to use the cycle’s configured target. An override replaces that target for this action only, for both restart checks and turning off. An empty override `{}` disables the target; enabling idle-off without any resolved controlled lights raises an error.

Set **Ignore starting scene** (`ignore_starting_scene: true`) on Next or Previous to always step from the remembered position, even when lights are off. This bypasses time, illuminance and sun elevation rules and lights-off restart. If no position is known, Next uses the first scene and Previous the last. Idle-off still applies if enabled. These options do not change the cycle’s saved settings or the Go to scene action.

## Scene editing and missing scenes

Administrators can add, remove and reorder scenes from the card, or use the Add scene, Remove scene and Move scene actions. A cycle must keep at least one scene. Removing a scene from the cycle removes its rules. Deleting it in Home Assistant keeps its reference until you restore it or remove it from the cycle; a missing scene appears under Settings → Repairs, and activation fails if the cycle reaches it.

Home Assistant can report a scene as applied even if a device did not change. Scene Cycler advances when the action reports success.

## Remote blueprint

Copy `blueprints/automation/scene_cycler/remote.yaml` into the same path in your Home Assistant configuration. Reload automations and create an automation from Scene Cycler remote. Choose a cycle and your remote’s triggers. For idle-off or per-action overrides, configure the Next/Previous action directly in your automation or script.
