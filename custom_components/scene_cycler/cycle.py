"""Home Assistant-independent cycle behavior."""

import asyncio
import math
import time


def starting_scene(mode, rules, scenes, now=None, illuminance=None):
    """Choose a configured start scene, falling back to the first scene."""
    rules = [rule for rule in rules if rule["scene"] in scenes]
    if not rules:
        return scenes[0]
    if mode == "time":
        current = now.hour * 3600 + now.minute * 60 + now.second
        def key(rule):
            parts = [int(part) for part in rule["time"].split(":")]
            return parts[0] * 3600 + parts[1] * 60 + (parts[2] if len(parts) > 2 else 0)
        ordered = sorted(rules, key=key)
        return next((rule["scene"] for rule in reversed(ordered) if key(rule) <= current), ordered[-1]["scene"])
    if mode in ("illuminance", "sun"):
        try:
            value = float(illuminance)
        except (TypeError, ValueError):
            return scenes[0]
        if not math.isfinite(value) or (mode == "illuminance" and value < 0) or (mode == "sun" and not -90 <= value <= 90):
            return scenes[0]
        matching = [rule for rule in rules if rule["minimum"] <= value]
        return max(matching, key=lambda rule: rule["minimum"])["scene"] if matching else scenes[0]
    return scenes[0]


def prune_rules(values, scenes):
    """Remove rules for scenes no longer in the cycle."""
    result = dict(values)
    for key in ("time_rules", "illuminance_rules", "sun_rules"):
        if key in result:
            result[key] = [rule for rule in result[key] if rule["scene"] in scenes]
    return result


class CycleError(ValueError):
    """A scene the cycle cannot apply; scene holds its entity ID."""

    def __init__(self, scene, message):
        super().__init__(message)
        self.scene = scene


class SceneNotInCycle(CycleError):
    def __init__(self, scene):
        super().__init__(scene, f"Scene {scene} is not in this cycle")


class SceneMissing(CycleError):
    def __init__(self, scene):
        super().__init__(scene, f"Scene {scene} is missing")


class SceneAlreadyInCycle(CycleError):
    def __init__(self, scene):
        super().__init__(scene, f"Scene {scene} is already in this cycle")


class LastScene(CycleError):
    def __init__(self, scene):
        super().__init__(scene, f"Scene {scene} is the cycle's only scene")


def _index(scenes, position):
    """0-based index for a 1-based position, clamped to the list; None means the end."""
    if position is None:
        return len(scenes)
    return min(max(int(position), 1), len(scenes) + 1) - 1


def add_scene(scenes, scene, position=None):
    """Return scenes with scene inserted at a 1-based position (default: the end)."""
    if scene in scenes:
        raise SceneAlreadyInCycle(scene)
    result = list(scenes)
    result.insert(_index(result, position), scene)
    return result


def remove_scene(scenes, scene):
    """Return scenes without scene; a cycle keeps at least one scene."""
    if scene not in scenes:
        raise SceneNotInCycle(scene)
    if len(scenes) == 1:
        raise LastScene(scene)
    return [item for item in scenes if item != scene]


def move_scene(scenes, scene, position):
    """Return scenes with scene moved to a 1-based position, clamped to the list."""
    if scene not in scenes:
        raise SceneNotInCycle(scene)
    result = [item for item in scenes if item != scene]
    result.insert(_index(result, position), scene)
    return result


class NoControlledLights(ValueError):
    """Turning lights off needs a target that resolves to at least one light."""


OFF_STEP = "__off_step__"


class SceneCycle:
    """Serialize activations and remember only successfully applied scenes."""

    def __init__(self, scenes, start_over_lights, last_scene, get_state, activate, save, choose_start=None,
                 last_step_at=None, now=None, off_step=False):
        """start_over_lights() returns the light entity IDs to check at each Next (resolved then, so new
        lights in a chosen area count)."""
        self.scenes = scenes
        self.off_step = off_step
        self._start_over_lights = start_over_lights
        self.last_scene = last_scene
        self._get_state = get_state
        self._activate = activate
        self._save = save
        self._choose_start = choose_start
        self.last_step_at = last_step_at
        self._now = now or time.time
        self._lock = asyncio.Lock()
        self._listeners = []

    def add_listener(self, listener):
        """Call listener() after the position changes; return a remover."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener) if listener in self._listeners else None

    def _notify(self):
        for listener in list(self._listeners):
            listener()

    async def next_scene(self, transition=None, *, turn_off_after=None, start_over_lights=None,
                         ignore_starting_scene=False, turn_off=None):
        """Apply the next scene; leave progress intact if activation fails.

        transition is passed to activate() as is (None means the cycle's default)."""
        def choose(lights):
            if self.last_scene not in self.scenes or (not ignore_starting_scene and self._should_start_over(lights)):
                return self._choose_start() if self._choose_start and not ignore_starting_scene else self.scenes[0]
            if self.off_step and self.last_scene == self.scenes[-1]:
                return OFF_STEP
            return self.scenes[(self.scenes.index(self.last_scene) + 1) % len(self.scenes)]
        return await self._apply(choose, transition, step=True, turn_off_after=turn_off_after,
                                 start_over_lights=start_over_lights, turn_off=turn_off)

    def _should_start_over(self, lights=None):
        """True if at least one start-over light is on or off and none is on.

        Lights in any other state (unavailable, unknown, missing) are ignored.
        """
        states = [self._get_state(light) for light in (self._start_over_lights() if lights is None else lights)]
        known = [state for state in states if state in ("on", "off")]
        return bool(known) and "on" not in known

    async def previous_scene(self, transition=None, *, turn_off_after=None, start_over_lights=None,
                             ignore_starting_scene=False, turn_off=None):
        """Apply the previous scene, wrapping to the last.

        Start-over lights restart only in time and illuminance modes (with choose_start)."""
        def choose(lights):
            if self.last_scene == OFF_STEP:
                return self.scenes[-1]
            if self._choose_start and not ignore_starting_scene and (self.last_scene not in self.scenes or self._should_start_over(lights)):
                return self._choose_start()
            if self.last_scene not in self.scenes:
                return self.scenes[-1]
            return self.scenes[self.scenes.index(self.last_scene) - 1]
        return await self._apply(choose, transition, step=True, turn_off_after=turn_off_after,
                                 start_over_lights=start_over_lights, turn_off=turn_off)

    async def go_to_scene(self, scene, transition=None):
        """Apply a scene from this cycle and continue from it."""
        def choose():
            if scene not in self.scenes:
                raise SceneNotInCycle(scene)
            return scene
        return await self._apply(choose, transition)

    async def follow(self, scene):
        """Move to a scene of this cycle that was turned on elsewhere, without activating it.

        Waits for an activation in progress; the cycle's own activation then already holds the
        position, so following it changes nothing. Returns True if the position moved.
        """
        if scene not in self.scenes:
            return False
        async with self._lock:
            if scene == self.last_scene:
                return False
            self.last_scene = scene
            await self._save(scene)
        self._notify()
        return True

    async def fill_unknown(self, activated):
        """Set an unknown position to the most recently activated scene, without activating it.

        activated maps scene entity IDs to their last activation time (comparable values, None if
        never). Returns True if the position was set.
        """
        if self.last_scene in self.scenes or self.last_scene == OFF_STEP:
            return False
        times = {scene: activated.get(scene) for scene in self.scenes}
        known = [scene for scene in self.scenes if times[scene] is not None]
        if not known:
            return False
        latest = max(known, key=times.get)
        async with self._lock:
            if self.last_scene in self.scenes or self.last_scene == OFF_STEP:
                return False
            self.last_scene = latest
            await self._save(latest)
        self._notify()
        return True

    async def _apply(self, choose, transition, *, step=False, turn_off_after=None,
                     start_over_lights=None, turn_off=None):
        """Activate choose()'s scene under the lock."""
        async with self._lock:
            lights = self._start_over_lights() if step and start_over_lights is None else start_over_lights or []
            if step and turn_off_after:
                if not lights:
                    raise NoControlledLights()
                on = [light for light in lights if self._get_state(light) == "on"]
                if on and (self.last_step_at is None or self._now() - self.last_step_at >= turn_off_after * 60):
                    await turn_off(on, transition)
                    self.last_step_at = self._now()
                    await self._save(self.last_scene)
                    return None
            scene = choose(lights) if step else choose()
            if scene == OFF_STEP:
                if not lights:
                    raise NoControlledLights()
                await turn_off(lights, transition)
            else:
                if self._get_state(scene) is None:
                    raise SceneMissing(scene)
                await self._activate(scene, transition)
            self.last_scene = scene
            if step:
                self.last_step_at = self._now()
            await self._save(scene)
        self._notify()
        return scene


def scene_labels(scenes, get_name):
    """Map each scene to a select label: its friendly name, with the entity ID appended to duplicates.

    get_name(entity_id) returns the friendly name or None; scenes without one show their entity ID.
    """
    names = {scene: (get_name(scene) or scene) for scene in scenes}
    counts = {}
    for name in names.values():
        counts[name] = counts.get(name, 0) + 1
    return {scene: name if counts[name] == 1 else f"{name} ({scene})" for scene, name in names.items()}
