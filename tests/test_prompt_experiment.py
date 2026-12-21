import unittest

from legacy.phase1.prompt import STATE_PROBE, build_system_prompt
from legacy.phase1.tuned_prompts import get_prompt_set


class PromptExperimentTest(unittest.TestCase):
    def test_v150_prompt_unchanged_and_registry(self):
        p = get_prompt_set("v150", "duo")
        self.assertEqual(p["system"], build_system_prompt("duo"))
        self.assertEqual(p["probe"], STATE_PROBE)
        self.assertEqual(
            p["system_sha256"],
            "d921916df6b7b564dd1308a22ab97d18d771b249b96bcee34a5e39c5bdcf5c53",
        )
        self.assertEqual(
            p["probe_sha256"],
            "a70133b64e9bc1080b96bb4c9c2139cb83e6e972e6175c6e5e7a933ef5db06e5",
        )

    def test_tuned_prompt_only_differs_by_text(self):
        a = get_prompt_set("v150", "duo")
        b = get_prompt_set("tuned", "duo")
        self.assertNotEqual(a["system"], b["system"])
        self.assertNotEqual(a["probe"], b["probe"])
        self.assertEqual(b["version"], "tuned")
        self.assertIn("N", b["system"])
        self.assertIn("D", b["system"])
        self.assertIn("animation", b["probe"])


if __name__ == "__main__":
    unittest.main()
