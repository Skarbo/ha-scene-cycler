<img src="custom_components/scene_cycler/brand/icon.png" alt="Scene Cycler icon" width="128">

# Scene Cycler

Cycle through your Home Assistant scenes in the order you choose. Use a dashboard, automation, or remote to move between scenes.

- Create separate cycles for different rooms.
- Pick a scene directly, or use Previous and Next.
- Start from a scene chosen by time or illuminance when selected lights are off.
- Keep the cycle in sync when a scene is activated elsewhere.

## Install

Requires Home Assistant 2026.11.2 or newer.

### Marketplace

1. Go to **Settings → Marketplace → Add from link**.
2. Enter `https://github.com/Skarbo/ha-scene-cycler` and select **Add**. Connect GitHub if prompted.
3. If asked for a type, select **Integration**. Open **Scene Cycler** and select **Install**.
4. Restart Home Assistant if prompted.

### Manual installation

1. Copy `custom_components/scene_cycler` to your Home Assistant configuration's `custom_components` folder.
2. Restart Home Assistant.

Create at least one scene under **Settings → Automations & scenes → Scenes** before adding a cycle.

## Create a cycle

1. Go to **Settings → Devices & services → Add integration** and select **Scene Cycler**.
2. Name your cycle and select its scenes in order.
3. Optionally choose **Lights to control**, a starting-scene mode and an illuminance sensor. Expand **Advanced** for following and transition settings.
4. Submit the form. If you chose time or illuminance, add rules and save the cycle. To edit it later, open its integration entry and select **Configure** (the gear icon).

To choose a starting scene by time or light level, select **Time-based** or **Illuminance-based** under **Mode**. Add rules, then save the cycle. You can edit or remove rules later. Illuminance uses the selected sensor when it reports lux; without a valid reading, the first scene is used. **Advanced** contains scene following and transition settings.

Time rules start at the chosen time and last until the next rule. The last rule wraps through midnight. Illuminance rules set the minimum lux for a scene; the highest matching minimum wins. For example, 0 lx could select Nightlight, 50 lx Relax, and 300 lx Energize. If the reading is unavailable or below every minimum, the first scene is used. An empty rule list also uses the first scene.

**Lights to control** selects lights, devices, areas or labels for lights-off restart and the optional idle-off action. Unavailable, unknown and missing lights are ignored. When at least one selected light reports on/off and none reports on, Next starts over. Time-based and illuminance-based modes also use their starting scene on Previous. When the position is unknown, these modes use their starting scene in either direction. In Scene cycle mode, Next starts with the first scene; Previous uses the last scene when position is unknown and otherwise steps backward, ignoring lights-off restart.

Once the lights-off restart condition no longer applies, presses follow the normal scene order. Changing time or illuminance alone never activates a scene. Removing a scene from the cycle removes its rules.

![Scene Cycler setup form](docs/images/setup.png)

![Scene Cycler integration entry with Configure gear](docs/images/integration-entry.png)

Each cycle has a select entity showing its current scene. **Follow scenes turned on elsewhere** is enabled by default. When another control activates a scene in the cycle, the next press continues after it.

## Dashboard

The dashboard card is optional. In dashboard edit mode, add a **Scene Cycler** card and choose your cycle. Select the list, grid, or button layout. Administrators can edit the scene list from the card or configure the cycle in its integration entry.

List and grid cards show a collapsible mode section above the scenes. Open it to see time slots (with “Until” times) or minimum-lux ranges and scene names. Administrators can choose **Edit mode and rules** to change mode, choose an illuminance sensor, and edit, add or remove rules directly in the list. **Save** applies the draft together; **Cancel** discards it. Saving rules never activates a scene. The button layout stays compact; use a list or grid card to manage rules.

**List**

![Scene Cycler list layout](docs/images/list.png)

**Grid**

![Scene Cycler grid layout](docs/images/grid.png)

**Button**

![Scene Cycler button layout](docs/images/button.png)

For a smaller control, add a **Tile** card for the cycle's select entity. Under **Features**, add **Scene Cycler: Previous and Next**. No dashboard resource setup is needed.

## Automations and remotes

Use the **Scene Cycler: Next scene**, **Previous scene**, and **Go to scene** actions in automations and scripts. Target a cycle's select entity or device. Areas and labels are also supported. You can override the transition time for each action.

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

Set **Ignore starting scene** (`ignore_starting_scene: true`) on Next or Previous to always step from the remembered position, even when lights are off. This bypasses time/illuminance rules and lights-off restart. If no position is known, Next uses the first scene and Previous the last. Idle-off still applies if enabled. These options do not change the cycle’s saved settings or the Go to scene action.

### Separate button actions

Example: use separate button triggers and a Choose action to run Next or Previous. Targets are hidden in the image; select your cycle for both actions. The example uses fictional button events; use the triggers provided by your remote.

![Example automation with next and previous button triggers](docs/images/automation.png)

Administrators can also use the **Add scene**, **Remove scene**, and **Move scene** actions to change a cycle's list.

For a remote, copy `blueprints/automation/scene_cycler/remote.yaml` into the same path in your Home Assistant configuration. Reload automations, then create an automation from **Scene Cycler remote** under **Settings → Automations & scenes → Blueprints**. Choose a cycle and the triggers for your remote's presses.

## Notes

- Each cycle remembers its position across restarts.
- A missing scene appears under **Settings → Repairs**. Remove it from the cycle or restore it.
- Home Assistant can report a scene as applied even if a device did not change. In that case, Scene Cycler advances because it received no error.
