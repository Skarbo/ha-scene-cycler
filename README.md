<img src="custom_components/scene_cycler/brand/icon.png" alt="Scene Cycler icon" width="96">

# Scene Cycler

Cycle through Home Assistant scenes with a dashboard, automation or remote. **Time-based**, **Illuminance-based** and **Sun elevation-based** modes choose a starting scene. An optional off-step or idle-press setting lets one button cycle scenes and turn lights off.

## Install

Requires **Home Assistant 2026.11.2 or newer**.

In **Settings → Marketplace → Add from link**, add `https://github.com/Skarbo/ha-scene-cycler`, select **Integration**, and install Scene Cycler. Restart Home Assistant if prompted.

For manual installation, copy `custom_components/scene_cycler` into your configuration’s `custom_components` folder, then restart Home Assistant.

## Create a cycle

1. Create scenes under **Settings → Automations & scenes → Scenes**.
2. Open **Settings → Devices & services → Add integration → Scene Cycler**.
3. Name the cycle, choose a **Mode**, and select scenes in order. Optionally choose **Lights to control** and an illuminance sensor. Sun elevation-based mode uses `sun.sun` to choose the starting scene.
4. Submit, add rules if needed, and **Save cycle**. Use **Configure** on the integration entry to edit later.

<img src="docs/images/setup.png" alt="Create a cycle with the Mode dropdown showing Scene cycle, Time-based and Illuminance-based" width="480">

| Mode | Starting scene |
| --- | --- |
| **Scene cycle** | First scene for Next; last scene for Previous when position is unknown. |
| **Time-based** | Scene for the current time slot. Each slot ends at the next start, including overnight. |
| **Illuminance-based** | Highest minimum lux at or below the reading; for example, 0 Nightlight, 50 Relax, 300 Energize. |
| **Sun elevation-based** | Highest minimum sun elevation at or below the current `sun.sun` elevation; for example, −90° Night, −6° Twilight, 20° Day. |

Time, illuminance and sun starting scenes apply when position is unknown or controlled lights are off. In Scene cycle mode, lights-off restart applies only to Next. Changes to time, illuminance or sun elevation never activate scenes alone. Empty rules, an invalid reading or a reading below every minimum fall back to the first scene.

| Setting | Purpose |
| --- | --- |
| **Lights to control** | Lights, devices, areas or labels used for lights-off restart, the off-step and optional idle-off. Unknown/unavailable lights are ignored when checking whether lights are off. |
| **Illuminance sensor** | Sensor measured in lux (`lx`), used by Illuminance-based mode. |
| **Advanced → Follow scenes turned on elsewhere** | Continue from a scene activated by another control. Enabled by default. |
| **Advanced → Turn lights off after last scene** | Next turns Lights to control off after the last scene. The following Next starts over; Previous from off returns to the last scene. Disabled by default. |
| **Advanced → Transition** | Fade time in seconds, where supported. Actions can override it. |

## Dashboard

Add a **Scene Cycler** card and choose **List**, **Grid** or **Button**. Tap a scene to activate it, or use Previous/Next. The button layout uses tap for Next and hold for details. Each cycle has a select entity named after the cycle, showing its current scene. Choosing an option activates that scene.

List/grid cards show collapsible time, illuminance and sun rules. Administrators can edit scenes, mode, sensor and rule rows. **Save** applies the rule draft; **Cancel** discards it. Saving rules never activates a scene.

For compact controls, add **Scene Cycler: Previous and Next** to a Tile card. No resource setup is needed.

## Automations and one-button control

Use **Next scene**, **Previous scene** or **Go to scene**. Target a cycle’s select entity or device; areas and labels are supported too.

Next/Previous have these optional action settings:

| Option | Default | Effect |
| --- | --- | --- |
| **Turn off on idle press** (`turn_off_on_idle`) | Off | If controlled lights are on and the cycle is idle, a press turns selected on lights off instead of applying a scene. |
| **Idle time** (`idle_minutes`) | 5 minutes | Idle interval shared by successful Next/Previous presses for this cycle. No prior activity counts as idle. |
| **Lights to control (override)** (`start_over_lights`) | Cycle’s target | Replace the light target for this call’s restart checks, off-step and idle-off. |
| **Ignore starting scene** (`ignore_starting_scene`) | Off | Step from remembered position, bypassing starting-scene rules and lights-off restart. Idle-off still applies if enabled. |
| **Transition** (`transition`) | Cycle’s setting | Override the fade time. Also available on Go to scene. |

For one-button control, enable idle-off on your button’s action. Recent presses cycle; a later press turns lights off. **This never schedules an automatic turn-off.**

```yaml
action: scene_cycler.next_scene
target:
  entity_id: select.living_room_scenes  # Replace with your cycle’s select.
data:
  turn_off_on_idle: true
  idle_minutes: 5
```

Position and activity survive restarts. See [advanced configuration](docs/advanced.md) for exact behavior, target overrides, scene deletion and the remote blueprint.

<details>
<summary>Screenshots</summary>

<img src="docs/images/list.png" alt="List layout" width="360">
<img src="docs/images/grid.png" alt="Grid layout" width="360">
<img src="docs/images/button.png" alt="Button layout" width="360">
<img src="docs/images/time-based.png" alt="Time slots including overnight" width="420">
<img src="docs/images/illuminance-based.png" alt="Illuminance ranges and scene names" width="420">
<img src="docs/images/edit-illuminance-rules.png" alt="Inline rule editor with Save and Cancel" width="420">

</details>

See [0.3.0 release notes](docs/releases/0.3.0.md). After upgrading, restart Home Assistant and reload open dashboards.
