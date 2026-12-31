"""Tests for husdplugins/outputprocessors/portablereferences.py (hython only)."""

import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("hou")
pytest.importorskip("husd")

PROCESSOR_FILE = (
    Path(__file__).resolve().parents[3]
    / "husdplugins" / "outputprocessors" / "portablereferences.py"
)


@pytest.fixture
def processor(tmp_path):
    spec = importlib.util.spec_from_file_location("portablereferences", PROCESSOR_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    result = module.usdOutputProcessor()()
    result.output_dir = tmp_path.as_posix()
    return result


def _reference(processor, asset_path):
    return processor.processReferencePath(asset_path, processor.output_dir + "/main.usda", False)


@pytest.mark.parametrize("asset_path", [
    "OmniPBR.mdl",
    "nvidia/aux_definitions.mdl",
    "omniverse://server/lib/a.usd",
    "https://example.com/a.usd",
    '`"${PROJECT_ROOT}/a.usd"`',
])
def test_paths_that_are_not_files_are_left_alone(processor, asset_path):
    assert _reference(processor, asset_path) == asset_path


def test_paths_under_the_output_folder_become_relative(processor, tmp_path):
    (tmp_path / "tex").mkdir()
    (tmp_path / "tex" / "a.exr").touch()
    for asset_path in (tmp_path.as_posix() + "/tex/a.exr", "./tex/a.exr", "tex/a.exr"):
        assert _reference(processor, asset_path) == "./tex/a.exr"


def test_paths_outside_the_output_folder_stay_absolute(processor, tmp_path):
    outside = tmp_path.parent.as_posix() + "/lib/a.usd"
    assert _reference(processor, outside) == outside
