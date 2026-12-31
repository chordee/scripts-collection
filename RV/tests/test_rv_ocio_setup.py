"""Tests for rv_ocio_setup."""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

# Ensure RV/Python is in sys.path
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
RV_PYTHON_DIR = os.path.join(os.path.dirname(SCRIPT_DIR), "Python")
if RV_PYTHON_DIR not in sys.path:
    sys.path.insert(0, RV_PYTHON_DIR)


class FakeColorSpace:
    def __init__(self, name):
        self._name = name

    def getName(self):
        return self._name


class FakeConfig:
    def __init__(self, default_display="sRGB", default_view="ACES 1.0 - SDR Video", views=None, colorspaces=None,
                 file_rules=None, major_version=2, strict_parsing=True):
        self.strict_parsing = strict_parsing
        self.file_rules = file_rules or {}
        self.major_version = major_version
        self.default_display = default_display
        self.default_view = default_view
        self.views = views or ["Raw", "ACES 1.0 - SDR Video", "ACES 2.0 - SDR 100 nits (Rec.709)"]
        self.colorspaces = [FakeColorSpace(name) for name in (colorspaces or ["ACEScg", "ACES2065-1", "sRGB"])]

    def getDefaultDisplay(self):
        return self.default_display

    def getDefaultView(self, display):
        return self.default_view

    def getViews(self, display):
        return self.views

    def getColorSpaces(self):
        return self.colorspaces

    def getColorSpace(self, name):
        return next((cs for cs in self.colorspaces if cs.getName() == name), None)

    def getMajorVersion(self):
        return self.major_version

    def getColorSpaceFromFilepath(self, path):
        return self.file_rules.get(os.path.splitext(path)[1], "default"), 0

    def parseColorSpaceFromString(self, media):
        if "acescg" in media.lower():
            return "ACEScg"
        # OCIO answers with the "default" role unless parsing is strict.
        return "" if self.strict_parsing else "ACES2065-1"

    def isStrictParsingEnabled(self):
        return self.strict_parsing

    def setStrictParsingEnabled(self, enabled):
        self.strict_parsing = enabled


class TestRvOcioSetup(unittest.TestCase):
    def setUp(self):
        # Create stubs for rv and PyOpenColorIO modules
        self.rv_commands_mock = MagicMock()
        self.rv_mock = MagicMock()
        self.rv_mock.commands = self.rv_commands_mock

        self.ocio_mock = MagicMock()
        self.ocio_mock.ROLE_SCENE_LINEAR = "scene_linear"

        self.modules_patcher = patch.dict(
            sys.modules,
            {
                "rv": self.rv_mock,
                "rv.commands": self.rv_commands_mock,
                "PyOpenColorIO": self.ocio_mock,
            },
        )
        self.modules_patcher.start()

        import rv_ocio_setup
        self.setup_mod = rv_ocio_setup

    def tearDown(self):
        self.modules_patcher.stop()

    def test_resolve_default_view_prefers_preferred_views(self):
        config = FakeConfig(
            default_view="Standard",
            views=["Standard", "ACES 1.0 - SDR Video", "ACES 2.0 - SDR 100 nits (Rec.709)"],
        )
        # Should pick the first preferred view found in available views
        resolved = self.setup_mod._resolve_default_view(config, "sRGB")
        self.assertEqual(resolved, "ACES 2.0 - SDR 100 nits (Rec.709)")

    def test_resolve_default_view_fallback_to_default(self):
        config = FakeConfig(
            default_view="FilmTone",
            views=["Standard", "FilmTone"],
        )
        resolved = self.setup_mod._resolve_default_view(config, "sRGB")
        self.assertEqual(resolved, "FilmTone")

    def test_resolve_file_colorspace_parsed_from_filename(self):
        config = FakeConfig()
        cs = self.setup_mod._resolve_file_colorspace(config, "render.acescg.exr", {})
        self.assertEqual(cs, "ACEScg")

    def test_resolve_file_colorspace_fallback_to_default_setting(self):
        config = FakeConfig(colorspaces=["ACEScg", "Output - sRGB"])
        cs = self.setup_mod._resolve_file_colorspace(config, "render.exr", {"default_setting": "Output - sRGB"})
        self.assertEqual(cs, "Output - sRGB")

    def test_resolve_file_colorspace_fallback_to_acescg_when_available(self):
        config = FakeConfig(colorspaces=["ACEScg", "sRGB"])
        cs = self.setup_mod._resolve_file_colorspace(config, "render.exr", {})
        self.assertEqual(cs, "ACEScg")

    def test_resolve_file_colorspace_fallback_to_scene_linear_when_acescg_absent(self):
        config = FakeConfig(colorspaces=["sRGB", "Rec709"])
        cs = self.setup_mod._resolve_file_colorspace(config, "render.exr", {})
        self.assertEqual(cs, "scene_linear")

    def test_resolve_file_colorspace_ignores_default_setting_missing_from_config(self):
        # RV sends OCIO_DEFAULTS["OCIOFile"] back when Active is toggled by hand.
        config = FakeConfig(colorspaces=["sRGB", "Rec709"])
        cs = self.setup_mod._resolve_file_colorspace(config, "render.exr", {"default_setting": "ACEScg"})
        self.assertEqual(cs, "scene_linear")

    def test_resolve_file_colorspace_uses_the_config_file_rules(self):
        config = FakeConfig(file_rules={".jpg": "sRGB", ".mov": "Rec709"})
        for media, expected in (("ref.jpg", "sRGB"), ("daily.mov", "Rec709")):
            self.assertEqual(
                self.setup_mod._resolve_file_colorspace(config, media, {"default_setting": "ACEScg"}), expected)

    def test_file_rules_apply_when_the_config_does_not_parse_strictly(self):
        config = FakeConfig(file_rules={".jpg": "sRGB"}, strict_parsing=False)
        for media, expected in (("ref.jpg", "sRGB"), ("ref_acescg.jpg", "ACEScg"), ("beauty.exr", "ACEScg")):
            self.assertEqual(self.setup_mod._resolve_file_colorspace(config, media, {}), expected)
        self.assertFalse(config.isStrictParsingEnabled())

    def test_version_1_config_keeps_its_own_fallback(self):
        config = FakeConfig(major_version=1, strict_parsing=False)
        self.assertEqual(self.setup_mod._resolve_file_colorspace(config, "ref.jpg", {}), "ACES2065-1")

    def test_exr_stays_acescg_even_when_a_file_rule_covers_it(self):
        # The built-in ACES configs map *.exr to ACES2065-1.
        config = FakeConfig(file_rules={".exr": "ACES2065-1"})
        self.assertEqual(self.setup_mod._resolve_file_colorspace(config, "beauty.exr", {}), "ACEScg")

    def test_display_referred_media_keeps_the_rv_pipeline_without_file_rules(self):
        self.rv_commands_mock.nodeType.return_value = "RVLinearizePipelineGroup"
        for media in ("ref.jpg", "ui.png", "daily.mov"):
            nodes = self.setup_mod.ocio_node_from_media(
                FakeConfig(major_version=1), "linearize_node", ["RVLinearize", "RVLensWarp"], media=media)
            self.assertEqual([n["nodeType"] for n in nodes], ["RVLinearize", "RVLensWarp"], media)

    def test_ocio_node_from_media_display_pipeline(self):
        self.rv_commands_mock.nodeType.return_value = "RVDisplayPipelineGroup"
        config = FakeConfig()
        nodes = self.setup_mod.ocio_node_from_media(config, "display_node", ["defaultNode"])
        self.assertEqual(len(nodes), 1)
        self.assertEqual(nodes[0]["nodeType"], "OCIODisplay")
        self.assertEqual(nodes[0]["properties"]["ocio.function"], "display")
        self.assertEqual(nodes[0]["properties"]["ocio_display.display"], "sRGB")

    def test_ocio_node_from_media_linearize_pipeline(self):
        self.rv_commands_mock.nodeType.return_value = "RVLinearizePipelineGroup"
        config = FakeConfig()
        nodes = self.setup_mod.ocio_node_from_media(config, "linearize_node", ["defaultNode"], media="shot_acescg.exr")
        self.assertEqual(len(nodes), 2)
        self.assertEqual(nodes[0]["nodeType"], "OCIOFile")
        self.assertEqual(nodes[0]["properties"]["ocio.inColorSpace"], "ACEScg")
        self.assertEqual(nodes[0]["properties"]["ocio_color.outColorSpace"], "scene_linear")
        self.assertEqual(nodes[1]["nodeType"], "RVLensWarp")

    def test_ocio_node_from_media_look_pipeline(self):
        self.rv_commands_mock.nodeType.return_value = "RVLookPipelineGroup"
        config = FakeConfig()
        nodes = self.setup_mod.ocio_node_from_media(config, "look_node", ["defaultNode"], attributes={"default_setting": "CoolGrade"})
        self.assertEqual(len(nodes), 1)
        self.assertEqual(nodes[0]["nodeType"], "OCIOLook")
        self.assertEqual(nodes[0]["properties"]["ocio_look.look"], "CoolGrade")


if __name__ == "__main__":
    unittest.main()
