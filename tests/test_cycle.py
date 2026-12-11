"""Behavioral tests that run without a Home Assistant installation."""

import asyncio
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("scene_cycle", Path(__file__).parents[1] / "custom_components/scene_cycler/cycle.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
SceneCycle = module.SceneCycle
SceneMissing = module.SceneMissing
SceneNotInCycle = module.SceneNotInCycle
scene_labels = module.scene_labels


class CycleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.states = {"scene.a": "scening", "scene.b": "scening", "scene.c": "scening", "light.reset": "on"}
        self.applied = []
        self.saved = []
        self.transitions = []

    def cycle(self, scenes=None, last=None, lights=(), activate=None):
        async def apply(scene, transition=None):
            self.applied.append(scene)
            self.transitions.append(transition)
        async def save(scene):
            self.saved.append(scene)
        return SceneCycle(scenes or ["scene.a", "scene.b"], lambda: list(lights), last, self.states.get, activate or apply, save)

    async def test_order_wrap_and_independent_cycles(self):
        first, second = self.cycle(), self.cycle(scenes=["scene.c", "scene.b"])
        self.assertEqual(await first.next_scene(), "scene.a")
        self.assertEqual(await second.next_scene(), "scene.c")
        self.assertEqual(await first.next_scene(), "scene.b")
        self.assertEqual(await first.next_scene(), "scene.a")
        self.assertEqual(await second.next_scene(), "scene.b")

    async def test_off_step_and_restart(self):
        cycle = self.cycle(last="scene.b", lights=["light.reset"])
        cycle.off_step = True
        off_calls = []
        async def turn_off(lights, transition):
            off_calls.append((lights, transition))
        await cycle.next_scene(2, turn_off=turn_off)
        self.assertEqual(off_calls, [(["light.reset"], 2)])
        self.assertEqual(cycle.last_scene, module.OFF_STEP)
        self.assertEqual(self.saved[-1], module.OFF_STEP)
        self.assertFalse(await cycle.fill_unknown({"scene.a": 1}))
        self.assertEqual(await cycle.previous_scene(turn_off=turn_off), "scene.b")
        await cycle.next_scene(turn_off=turn_off)
        self.assertEqual(await cycle.next_scene(turn_off=turn_off), "scene.a")

    async def test_off_step_failure_keeps_position(self):
        cycle = self.cycle(last="scene.b")
        cycle.off_step = True
        with self.assertRaises(module.NoControlledLights):
            await cycle.next_scene(turn_off=lambda *args: None)
        self.assertEqual(cycle.last_scene, "scene.b")
        cycle._start_over_lights = lambda: ["light.reset"]
        async def fail(*args):
            raise RuntimeError("failed")
        with self.assertRaises(RuntimeError):
            await cycle.next_scene(turn_off=fail)
        self.assertEqual(cycle.last_scene, "scene.b")
        self.assertEqual(self.saved, [])

    async def test_restart_and_reordered_or_removed_scene(self):
        self.assertEqual(await self.cycle(last="scene.a").next_scene(), "scene.b")
        self.assertEqual(await self.cycle(scenes=["scene.b", "scene.a", "scene.c"], last="scene.a").next_scene(), "scene.c")
        self.assertEqual(await self.cycle(last="scene.c").next_scene(), "scene.a")

    async def test_single_light_starts_over_only_when_explicitly_off(self):
        for state, expected in [("off", "scene.a"), ("on", "scene.b"), ("unavailable", "scene.b"), ("unknown", "scene.b"), (None, "scene.b")]:
            with self.subTest(state=state):
                self.states["light.reset"] = state
                self.assertEqual(await self.cycle(last="scene.a", lights=["light.reset"]).next_scene(), expected)

    async def test_several_lights_start_over_when_all_available_are_off(self):
        lights = ["light.one", "light.two", "light.three"]
        for states, expected in [
            (("off", "off", "off"), "scene.a"),
            (("off", "on", "off"), "scene.b"),
            (("off", "unavailable", None), "scene.a"),
            (("on", "unavailable", "off"), "scene.b"),
            (("unavailable", "unknown", None), "scene.b"),
        ]:
            with self.subTest(states=states):
                for light, state in zip(lights, states):
                    self.states[light] = state
                self.assertEqual(await self.cycle(last="scene.a", lights=lights).next_scene(), expected)

    async def test_no_lights_never_start_over(self):
        self.assertEqual(await self.cycle(last="scene.a").next_scene(), "scene.b")

    async def test_lights_resolved_at_each_next(self):
        resolved = ["light.one"]
        self.states.update({"light.one": "off", "light.two": "on"})
        async def apply(scene, transition=None):
            pass
        async def save(scene):
            pass
        cycle = SceneCycle(["scene.a", "scene.b", "scene.c"], lambda: list(resolved), "scene.a", self.states.get, apply, save)
        resolved.append("light.two")  # e.g. a light added to the area after setup
        self.assertEqual(await cycle.next_scene(), "scene.b")
        self.states["light.two"] = "off"
        self.assertEqual(await cycle.next_scene(), "scene.a")

    async def test_missing_scene_and_activation_failure_do_not_advance(self):
        cycle = self.cycle(last="scene.a")
        del self.states["scene.b"]
        with self.assertRaisesRegex(ValueError, "scene.b"):
            await cycle.next_scene()
        self.assertEqual(cycle.last_scene, "scene.a")
        self.assertEqual(self.saved, [])
        self.states["scene.b"] = "scening"
        async def fail(scene, transition=None):
            raise RuntimeError("activation failed")
        cycle = self.cycle(last="scene.a", activate=fail)
        with self.assertRaisesRegex(RuntimeError, "activation failed"):
            await cycle.next_scene()
        self.assertEqual(cycle.last_scene, "scene.a")
        self.assertEqual(self.saved, [])

    async def test_concurrent_presses_are_serialized_through_save(self):
        pending = 0
        async def activate(scene, transition=None):
            nonlocal pending
            pending += 1
            self.assertEqual(pending, 1)
            await asyncio.sleep(0.001)
            self.applied.append(scene)
            pending -= 1
        cycle = self.cycle(activate=activate)
        self.assertEqual(await asyncio.gather(*(cycle.next_scene() for _ in range(4))), ["scene.a", "scene.b", "scene.a", "scene.b"])
        self.assertEqual(self.saved, self.applied)

    async def test_previous_steps_back_and_wraps(self):
        cycle = self.cycle(scenes=["scene.a", "scene.b", "scene.c"], last="scene.c")
        self.assertEqual(await cycle.previous_scene(), "scene.b")
        self.assertEqual(await cycle.previous_scene(), "scene.a")
        self.assertEqual(await cycle.previous_scene(), "scene.c")
        self.assertEqual(self.saved, ["scene.b", "scene.a", "scene.c"])
        self.assertEqual(await cycle.next_scene(), "scene.a")

    async def test_previous_without_position_applies_last_scene(self):
        for last in (None, "scene.removed"):
            with self.subTest(last=last):
                self.assertEqual(await self.cycle(scenes=["scene.a", "scene.b", "scene.c"], last=last).previous_scene(), "scene.c")

    async def test_previous_ignores_start_over_lights(self):
        self.states["light.reset"] = "off"
        cycle = self.cycle(scenes=["scene.a", "scene.b", "scene.c"], last="scene.c", lights=["light.reset"])
        self.assertEqual(await cycle.previous_scene(), "scene.b")

    async def test_previous_missing_scene_and_failure_do_not_move(self):
        cycle = self.cycle(last="scene.b")
        del self.states["scene.a"]
        with self.assertRaisesRegex(ValueError, "scene.a"):
            await cycle.previous_scene()
        self.assertEqual(cycle.last_scene, "scene.b")
        self.states["scene.a"] = "scening"
        async def fail(scene, transition=None):
            raise RuntimeError("activation failed")
        cycle = self.cycle(last="scene.b", activate=fail)
        with self.assertRaisesRegex(RuntimeError, "activation failed"):
            await cycle.previous_scene()
        self.assertEqual(cycle.last_scene, "scene.b")
        self.assertEqual(self.saved, [])

    async def test_jump_applies_scene_and_next_continues_after_it(self):
        cycle = self.cycle(scenes=["scene.a", "scene.b", "scene.c"], last="scene.a")
        self.assertEqual(await cycle.go_to_scene("scene.c"), "scene.c")
        self.assertEqual((cycle.last_scene, self.applied, self.saved), ("scene.c", ["scene.c"], ["scene.c"]))
        self.assertEqual(await cycle.next_scene(), "scene.a")
        self.assertEqual(await cycle.go_to_scene("scene.b"), "scene.b")
        self.assertEqual(await cycle.previous_scene(), "scene.a")

    async def test_jump_to_scene_outside_cycle_fails_without_moving(self):
        cycle = self.cycle(last="scene.a")
        with self.assertRaisesRegex(SceneNotInCycle, "scene.c") as caught:
            await cycle.go_to_scene("scene.c")
        self.assertEqual(caught.exception.scene, "scene.c")
        self.assertEqual((cycle.last_scene, self.applied, self.saved), ("scene.a", [], []))

    async def test_jump_to_missing_scene_fails_without_moving(self):
        cycle = self.cycle(last="scene.a")
        del self.states["scene.b"]
        with self.assertRaisesRegex(SceneMissing, "scene.b is missing") as caught:
            await cycle.go_to_scene("scene.b")
        self.assertEqual(caught.exception.scene, "scene.b")
        self.assertEqual((cycle.last_scene, self.applied, self.saved), ("scene.a", [], []))

    async def test_transition_passed_to_activate(self):
        cycle = self.cycle(scenes=["scene.a", "scene.b", "scene.c"])
        await cycle.next_scene()
        await cycle.next_scene(transition=2.5)
        await cycle.previous_scene(transition=0)
        await cycle.go_to_scene("scene.c", transition=1)
        self.assertEqual(list(zip(self.applied, self.transitions)), [("scene.a", None), ("scene.b", 2.5), ("scene.a", 0), ("scene.c", 1)])

    async def test_listeners_notified_on_position_changes(self):
        cycle = self.cycle()
        seen = []
        remove = cycle.add_listener(lambda: seen.append(cycle.last_scene))
        await cycle.next_scene()
        await cycle.previous_scene()
        await cycle.go_to_scene("scene.a")
        self.assertEqual(seen, ["scene.a", "scene.b", "scene.a"])
        remove()
        remove()
        await cycle.next_scene()
        self.assertEqual(len(seen), 3)

    async def test_listeners_not_notified_when_activation_fails(self):
        async def fail(scene, transition=None):
            raise RuntimeError("activation failed")
        cycle = self.cycle(activate=fail)
        seen = []
        cycle.add_listener(lambda: seen.append(cycle.last_scene))
        with self.assertRaises(RuntimeError):
            await cycle.next_scene()
        with self.assertRaises(ValueError):
            await cycle.go_to_scene("scene.c")
        self.assertEqual(seen, [])

    async def test_follow_moves_position_without_activating(self):
        cycle = self.cycle(scenes=["scene.a", "scene.b", "scene.c"], last="scene.a")
        seen = []
        cycle.add_listener(lambda: seen.append(cycle.last_scene))
        self.assertTrue(await cycle.follow("scene.c"))
        self.assertEqual((cycle.last_scene, self.applied, self.saved, seen), ("scene.c", [], ["scene.c"], ["scene.c"]))
        self.assertEqual(await cycle.next_scene(), "scene.a")

    async def test_follow_ignores_current_and_foreign_scenes(self):
        cycle = self.cycle(last="scene.a")
        self.assertFalse(await cycle.follow("scene.a"))
        self.assertFalse(await cycle.follow("scene.other"))
        self.assertEqual((cycle.last_scene, self.saved), ("scene.a", []))

    async def test_follow_during_own_activation_changes_nothing(self):
        # HA reports the cycle's own activation while it is still running; following it then waits
        # for the lock and finds the position already there.
        followed = []
        async def activate(scene, transition=None):
            followed.append(asyncio.create_task(cycle.follow(scene)))
            await asyncio.sleep(0)
        cycle = self.cycle(last="scene.a", activate=activate)
        self.assertEqual(await cycle.next_scene(), "scene.b")
        self.assertFalse(await followed[0])
        self.assertEqual(self.saved, ["scene.b"])

    async def test_fill_unknown_takes_latest_activation(self):
        times = {"scene.a": 2, "scene.b": 5, "scene.c": None}
        for last in (None, "scene.removed"):
            with self.subTest(last=last):
                cycle = self.cycle(scenes=["scene.a", "scene.b", "scene.c"], last=last)
                self.assertTrue(await cycle.fill_unknown(times))
                self.assertEqual(cycle.last_scene, "scene.b")
        self.assertEqual(self.applied, [])

    async def test_fill_unknown_keeps_known_position_and_needs_a_time(self):
        cycle = self.cycle(last="scene.a")
        self.assertFalse(await cycle.fill_unknown({"scene.b": 9}))
        cycle = self.cycle()
        self.assertFalse(await cycle.fill_unknown({"scene.a": None}))
        self.assertFalse(await cycle.fill_unknown({}))
        self.assertIsNone(cycle.last_scene)
        self.assertEqual(self.saved, [])


class LabelTests(unittest.TestCase):
    def test_labels_use_friendly_names_in_cycle_order(self):
        names = {"scene.b": "Evening", "scene.a": "Morning"}
        labels = scene_labels(["scene.b", "scene.a"], names.get)
        self.assertEqual(list(labels.items()), [("scene.b", "Evening"), ("scene.a", "Morning")])

    def test_missing_or_unnamed_scene_shows_entity_id(self):
        self.assertEqual(scene_labels(["scene.a", "scene.gone"], {"scene.a": ""}.get), {"scene.a": "scene.a", "scene.gone": "scene.gone"})

    def test_rename_changes_label_but_not_mapping(self):
        names = {"scene.a": "Morning", "scene.b": "Evening"}
        before = scene_labels(["scene.a", "scene.b"], names.get)
        names["scene.a"] = "Sunrise"
        after = scene_labels(["scene.a", "scene.b"], names.get)
        self.assertEqual(before["scene.a"], "Morning")
        self.assertEqual(after, {"scene.a": "Sunrise", "scene.b": "Evening"})

    def test_duplicate_names_get_entity_id_appended(self):
        names = {"scene.a": "Cosy", "scene.b": "Cosy", "scene.c": "Bright"}
        labels = scene_labels(["scene.a", "scene.b", "scene.c"], names.get)
        self.assertEqual(labels, {"scene.a": "Cosy (scene.a)", "scene.b": "Cosy (scene.b)", "scene.c": "Bright"})
        self.assertEqual(len(set(labels.values())), 3)
        names["scene.b"] = "Calm"
        self.assertEqual(scene_labels(["scene.a", "scene.b", "scene.c"], names.get)["scene.a"], "Cosy")


class SceneListTests(unittest.TestCase):
    def test_add_at_end_or_position_clamped(self):
        self.assertEqual(module.add_scene(["a", "b"], "c"), ["a", "b", "c"])
        self.assertEqual(module.add_scene(["a", "b"], "c", 1), ["c", "a", "b"])
        self.assertEqual(module.add_scene(["a", "b"], "c", 2), ["a", "c", "b"])
        self.assertEqual(module.add_scene(["a", "b"], "c", 99), ["a", "b", "c"])
        with self.assertRaises(module.SceneAlreadyInCycle):
            module.add_scene(["a", "b"], "a")

    def test_remove_keeps_one_scene(self):
        self.assertEqual(module.remove_scene(["a", "b"], "a"), ["b"])
        with self.assertRaises(module.SceneNotInCycle):
            module.remove_scene(["a", "b"], "c")
        with self.assertRaises(module.LastScene):
            module.remove_scene(["a"], "a")

    def test_move_clamped(self):
        self.assertEqual(module.move_scene(["a", "b", "c"], "c", 1), ["c", "a", "b"])
        self.assertEqual(module.move_scene(["a", "b", "c"], "a", 2), ["b", "a", "c"])
        self.assertEqual(module.move_scene(["a", "b", "c"], "a", 3), ["b", "c", "a"])
        self.assertEqual(module.move_scene(["a", "b", "c"], "a", 9), ["b", "c", "a"])
        with self.assertRaises(module.SceneNotInCycle):
            module.move_scene(["a"], "b", 1)


class StartingSceneTests(unittest.IsolatedAsyncioTestCase):
    def test_time_boundaries_and_midnight(self):
        from datetime import time
        rules = [{"time": "07:00:00", "scene": "scene.a"}, {"time": "20:00:00", "scene": "scene.b"}]
        for current, expected in [(time(6, 59), "scene.b"), (time(7), "scene.a"), (time(20), "scene.b")]:
            self.assertEqual(module.starting_scene("time", rules, ["scene.a", "scene.b"], current), expected)

    def test_sun_thresholds_and_invalid_readings(self):
        rules = [{"minimum": -6, "scene": "scene.b"}, {"minimum": 20, "scene": "scene.c"}]
        scenes = ["scene.a", "scene.b", "scene.c"]
        for reading, expected in [(-7, "scene.a"), (-6, "scene.b"), (20, "scene.c"), (None, "scene.a"), (float("nan"), "scene.a"), (91, "scene.a")]:
            self.assertEqual(module.starting_scene("sun", rules, scenes, illuminance=reading), expected)

    def test_illuminance_thresholds_and_invalid_readings(self):
        rules = [{"minimum": 50, "scene": "scene.b"}, {"minimum": 300, "scene": "scene.c"}]
        scenes = ["scene.a", "scene.b", "scene.c"]
        for reading, expected in [(49, "scene.a"), (50, "scene.b"), (300, "scene.c"), ("unknown", "scene.a"), ("nan", "scene.a"), (-1, "scene.a")]:
            self.assertEqual(module.starting_scene("illuminance", rules, scenes, illuminance=reading), expected)

    async def test_both_directions_start_then_continue(self):
        states = {"scene.a": "ok", "scene.b": "ok", "scene.c": "ok", "light.x": "off"}
        async def activate(scene, transition):
            pass
        async def save(scene):
            pass
        cycle = SceneCycle(["scene.a", "scene.b", "scene.c"], lambda: ["light.x"], "scene.a", states.get, activate, save, lambda: "scene.b")
        self.assertEqual(await cycle.previous_scene(), "scene.b")
        states["light.x"] = "on"
        self.assertEqual(await cycle.previous_scene(), "scene.a")
        cycle.last_scene = None
        self.assertEqual(await cycle.next_scene(), "scene.b")
        self.assertEqual(await cycle.next_scene(), "scene.c")

    def test_prune_preserves_other_rules(self):
        values = {"time_rules": [{"scene": "scene.a"}, {"scene": "scene.b"}], "illuminance_rules": [{"scene": "scene.a"}]}
        self.assertEqual(module.prune_rules(values, ["scene.b"]), {"time_rules": [{"scene": "scene.b"}], "illuminance_rules": []})
        self.assertEqual(len(values["time_rules"]), 2)


class SingleButtonTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.time = 1000
        self.states = {"scene.a": "unknown", "scene.b": "unknown", "scene.c": "unknown",
                       "light.room": "off", "light.other": "on", "light.unavailable": "unavailable"}
        self.applied, self.off, self.saved = [], [], []

        async def activate(scene, transition):
            self.applied.append(scene)
            self.states["light.room"] = "on"

        async def save(scene):
            self.saved.append((scene, self.cycle.last_step_at))

        async def turn_off(lights, transition):
            self.off.append((lights, transition))
            await asyncio.sleep(0)
            for light in lights:
                self.states[light] = "off"

        self.turn_off = turn_off
        self.cycle = SceneCycle(["scene.a", "scene.b", "scene.c"], lambda: ["light.room", "light.unavailable"],
                                None, self.states.get, activate, save, choose_start=lambda: "scene.b", now=lambda: self.time)

    async def test_off_starts_recent_presses_cycle_idle_press_turns_off(self):
        cycle = self.cycle
        self.assertEqual(await cycle.next_scene(turn_off_after=5, turn_off=self.turn_off), "scene.b")
        self.time += 299
        self.assertEqual(await cycle.next_scene(turn_off_after=5, turn_off=self.turn_off), "scene.c")
        self.time += 299
        self.assertEqual(await cycle.previous_scene(turn_off_after=5, turn_off=self.turn_off), "scene.b")
        self.time += 300
        self.assertIsNone(await cycle.next_scene(transition=2, turn_off_after=5, turn_off=self.turn_off))
        self.assertEqual(self.off, [(["light.room"], 2)])
        self.assertEqual(cycle.last_scene, "scene.b")
        self.assertEqual(self.saved[-1], ("scene.b", self.time))
        self.assertEqual(self.states["light.other"], "on")
        self.assertEqual(await cycle.previous_scene(turn_off_after=5, turn_off=self.turn_off), "scene.b")
        self.assertEqual(self.applied, ["scene.b", "scene.c", "scene.b", "scene.b"])

    async def test_first_on_press_counts_as_idle_and_zero_disables(self):
        self.states["light.room"] = "on"
        self.assertIsNone(await self.cycle.previous_scene(turn_off_after=5, turn_off=self.turn_off))
        self.assertIsNone(self.cycle.last_scene)
        self.assertEqual(self.saved, [(None, 1000)])
        self.states["light.room"] = "on"
        self.time += 1000
        self.assertEqual(await self.cycle.next_scene(turn_off_after=0, turn_off=self.turn_off), "scene.b")
        self.assertEqual(len(self.off), 1)

    async def test_failed_actions_keep_activity_and_position(self):
        self.states["light.room"] = "on"
        async def fail(*args):
            raise RuntimeError("off failed")
        with self.assertRaisesRegex(RuntimeError, "off failed"):
            await self.cycle.next_scene(turn_off_after=5, turn_off=fail)
        self.assertIsNone(self.cycle.last_step_at)
        self.assertEqual(self.saved, [])
        self.states["light.room"] = "off"
        del self.states["scene.b"]
        with self.assertRaises(SceneMissing):
            await self.cycle.next_scene(turn_off_after=5, turn_off=self.turn_off)
        self.assertIsNone(self.cycle.last_step_at)
        self.assertEqual(self.off, [])

    async def test_bypass_steps_from_position_and_has_directional_fallback(self):
        self.cycle.last_scene = "scene.b"
        self.assertEqual(await self.cycle.next_scene(ignore_starting_scene=True), "scene.c")
        self.states["light.room"] = "off"
        self.assertEqual(await self.cycle.previous_scene(ignore_starting_scene=True), "scene.b")
        self.cycle.last_scene = None
        self.assertEqual(await self.cycle.previous_scene(ignore_starting_scene=True), "scene.c")
        self.cycle.last_scene = None
        self.assertEqual(await self.cycle.next_scene(ignore_starting_scene=True), "scene.a")
        self.time += 300
        self.assertIsNone(await self.cycle.next_scene(ignore_starting_scene=True, turn_off_after=5, turn_off=self.turn_off))
        self.assertEqual(self.cycle.last_scene, "scene.a")

    async def test_override_replaces_default_and_empty_can_disable_restart(self):
        self.states["light.room"] = "on"
        self.states["light.other"] = "off"
        self.cycle.last_scene = "scene.b"
        self.assertEqual(await self.cycle.next_scene(start_over_lights=["light.other"], turn_off_after=5, turn_off=self.turn_off), "scene.b")
        self.assertEqual(self.off, [])
        self.states["light.room"] = "off"
        self.assertEqual(await self.cycle.next_scene(start_over_lights=[]), "scene.c")
        with self.assertRaises(module.NoControlledLights):
            await self.cycle.next_scene(start_over_lights=[], turn_off_after=5, turn_off=self.turn_off)

    async def test_off_and_following_press_are_serialized(self):
        self.states["light.room"] = "on"
        results = await asyncio.gather(*(self.cycle.next_scene(turn_off_after=5, turn_off=self.turn_off) for _ in range(2)))
        self.assertEqual(results, [None, "scene.b"])
        self.assertEqual(len(self.off), 1)
        self.assertEqual(self.applied, ["scene.b"])

    async def test_jump_follow_and_fill_do_not_reset_step_activity(self):
        self.cycle.last_step_at = 42
        await self.cycle.go_to_scene("scene.c")
        await self.cycle.follow("scene.a")
        self.cycle.last_scene = None
        await self.cycle.fill_unknown({"scene.b": 10})
        self.assertEqual(self.cycle.last_step_at, 42)
        self.assertTrue(all(timestamp == 42 for _, timestamp in self.saved))
        self.assertIsNone(await self.cycle.previous_scene(turn_off_after=5, turn_off=self.turn_off))


if __name__ == "__main__":
    unittest.main()
