from __future__ import annotations

import contextlib
import io
import os
import re
import sys
import tempfile
import types
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from scripts.package_skill import package_skill
from scripts.validate_skills import validate_skill

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
SKILL_ROOT = REPOSITORY_ROOT / "skills" / "frontend-design"
SKILL_PATH = SKILL_ROOT / "SKILL.md"
ROLL_PATH = SKILL_ROOT / "scripts" / "roll.py"


def load_roll() -> types.ModuleType:
    """Load scripts/roll.py without writing bytecode into the skill directory."""
    module = types.ModuleType("frontend_design_roll")
    module.__file__ = str(ROLL_PATH)
    sys.modules[module.__name__] = module  # dataclasses look their module up while decorating
    source = ROLL_PATH.read_text(encoding="utf-8")
    exec(compile(source, str(ROLL_PATH), "exec"), module.__dict__)  # noqa: S102
    return module


roll = load_roll()


def run_cli(*argv: str, environment: dict[str, str] | None = None) -> str:
    output = io.StringIO()
    with (
        mock.patch.dict(os.environ, environment or {}, clear=False),
        contextlib.redirect_stdout(output),
    ):
        assert roll.main(list(argv)) == 0
    return output.getvalue()


class RollTests(unittest.TestCase):
    def test_same_seed_deals_the_same_hands(self) -> None:
        self.assertEqual(roll.deal("workspace-123"), roll.deal("workspace-123"))
        self.assertNotEqual(roll.deal("workspace-123"), roll.deal("workspace-124"))

    def test_hands_are_real_alternatives(self) -> None:
        for seed in (f"ws-{n}" for n in range(200)):
            hands = roll.deal(seed)
            self.assertEqual(len(hands), 3)
            for attribute in ("strategy", "type_class", "hero", "moment"):
                self.assertEqual(
                    len({getattr(hand, attribute) for hand in hands}), 3, (seed, attribute)
                )
            hues = [hand.hue for hand in hands]
            for first_index, first in enumerate(hues):
                for second in hues[first_index + 1 :]:
                    gap = abs(first - second) % 360
                    self.assertGreaterEqual(min(gap, 360 - gap), 60, (seed, hues))
            for hand in hands:
                self.assertTrue(0 <= hand.hue < 360)
                self.assertFalse(265 <= hand.hue < 325, (seed, hand.hue))  # no violets
                self.assertTrue(2 <= hand.candidate <= 5)
                self.assertIn(hand.scheme, roll.SCHEMES[hand.strategy])

    def test_never_deals_the_cream_serif_rust_look(self) -> None:
        for seed in (f"ws-{n}" for n in range(3000)):
            for hand in roll.deal(seed):
                warm_serif_on_light = (
                    hand.scheme == "light"
                    and hand.strategy != "gallery"
                    and 15 <= hand.hue <= 75
                    and hand.type_class in roll.SERIF_CLASSES
                )
                self.assertFalse(warm_serif_on_light, (seed, hand))

    def test_first_hands_spread_across_every_option(self) -> None:
        strategies: Counter[str] = Counter()
        classes: Counter[str] = Counter()
        for n in range(3000):
            hand = roll.deal(f"project-{n}")[0]
            strategies[hand.strategy] += 1
            classes[hand.type_class] += 1
        self.assertEqual(set(strategies), set(roll.STRATEGIES))
        self.assertEqual(set(classes), set(roll.TYPE_CLASSES))
        self.assertLess(max(strategies.values()), 2 * min(strategies.values()))
        self.assertLess(max(classes.values()), 2 * min(classes.values()))

    def test_deals_choices_not_assets(self) -> None:
        text = roll.render(roll.deal("workspace-123"))
        self.assertNotIn("#", text.replace("Hand ", ""))
        self.assertNotIn("@fontsource", text)
        self.assertIn("candidate", text)
        self.assertNotRegex(text, r"oklch\(")


class RollCommandTests(unittest.TestCase):
    def test_seed_flag_repeats_the_roll_and_names_the_seed(self) -> None:
        first = run_cli("--seed", "harbourside")
        self.assertEqual(first, run_cli("--seed", "harbourside"))
        self.assertIn("Roll `harbourside`", first)
        self.assertIn(roll.render(roll.deal("harbourside")), first)

    def test_environment_seed_is_used_without_a_flag(self) -> None:
        output = run_cli(environment={roll.SEED_ENVIRONMENT_VARIABLE: "eval-seed"})
        self.assertIn("Roll `eval-seed`", output)
        self.assertIn(roll.render(roll.deal("eval-seed")), output)

    def test_without_a_seed_each_roll_is_fresh_and_reproducible(self) -> None:
        environment = {roll.SEED_ENVIRONMENT_VARIABLE: ""}
        seeds = set()
        for _ in range(5):
            match = re.search(r"Roll `([^`]+)`", run_cli(environment=environment))
            assert match is not None
            seeds.add(match.group(1))
        self.assertEqual(len(seeds), 5)
        seed = seeds.pop()
        self.assertIn(roll.render(roll.deal(seed)), run_cli("--seed", seed))

    def test_count_is_bounded(self) -> None:
        self.assertEqual(run_cli("--seed", "x", "--count", "2").count("**Hand "), 2)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            roll.main(["--count", "9"])


class SkillTests(unittest.TestCase):
    def test_skill_validates_and_packages(self) -> None:
        self.assertEqual(validate_skill(SKILL_ROOT), [])
        with tempfile.TemporaryDirectory() as directory:
            archive, checksum = package_skill(SKILL_ROOT, Path(directory))
            self.assertTrue(archive.exists())
            self.assertTrue(checksum.exists())

    def test_instructions_send_the_agent_to_the_roll(self) -> None:
        text = SKILL_PATH.read_text(encoding="utf-8")
        self.assertIn("scripts/roll.py", text)
        self.assertIn("Never pick a look yourself", text)
        self.assertIn("The user's words beat `DESIGN.md`", text)
        for template_syntax in ("{{", "{%", "{#"):
            self.assertNotIn(template_syntax, text)


if __name__ == "__main__":
    unittest.main()
