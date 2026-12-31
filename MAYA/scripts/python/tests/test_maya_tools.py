"""Tests for the Maya tabs and utils that need a Maya session.

Run with mayapy (``pip install pytest`` into it first); skipped elsewhere:
    mayapy -m pytest tests/test_maya_tools.py
"""

import os
from unittest import mock

import pytest

pytest.importorskip("maya.standalone")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6 import QtWidgets
except ImportError:
    from PySide2 import QtWidgets

# Before initialize(), which would otherwise leave a QCoreApplication behind.
APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

import maya.standalone

maya.standalone.initialize()

from maya import cmds

cmds.loadPlugin("mayaUsdPlugin", quiet=True)

from pxr import Usd, UsdGeom, UsdShade, UsdSkel

from tabs import system_tab, usd_tab
from utils.compare_bindposes import compare_dagpose_nodes, compare_skincluster_bindposes
from utils.materials_assignment import build_materials_assignment_stage
from utils.usd_preview_shader import build_usd_preview_shader


@pytest.fixture(autouse=True)
def _new_scene():
    cmds.file(new=True, force=True)


@pytest.fixture
def dialogs():
    with mock.patch.object(system_tab.QtWidgets, "QMessageBox") as message_box:
        yield message_box


def _assign(material, target):
    if not cmds.objExists(material):
        cmds.shadingNode("lambert", asShader=True, name=material)
    group = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=material + "SG")
    cmds.connectAttr(material + ".outColor", group + ".surfaceShader")
    cmds.sets(target, edit=True, forceElement=group)


def _skinned_cube(joint, name):
    cube = cmds.polyCube(name=name)[0]
    return cmds.skinCluster(joint, cube, toSelectedBones=True, name=name + "_skin")[0]


def test_main_window_builds():
    import main
    widget = main.MainWidget(None)
    assert [widget.tabs.tabText(i) for i in range(widget.tabs.count())] == ["System", "USD", "Shader"]


def test_parent_shape_keeps_the_children_of_the_source(dialogs):
    source = cmds.circle(name="ctlA")[0]
    child = cmds.parent(cmds.polyCube(name="childGeo")[0], source)[0]
    target = cmds.group(empty=True, name="ctlB")
    cmds.select([source, target])
    system_tab.System_Tab().parent_shape()
    assert cmds.listRelatives(target, shapes=True) == ["ctlAShape"]
    assert cmds.objExists(source) and cmds.objExists(child)


def test_parent_shape_removes_an_empty_source(dialogs):
    source = cmds.circle(name="ctlA")[0]
    target = cmds.group(empty=True, name="ctlB")
    cmds.select([source, target])
    system_tab.System_Tab().parent_shape()
    assert not cmds.objExists(source)


def _reference(tmp_path, name):
    path = (tmp_path / (name + ".ma")).as_posix()
    cmds.file(new=True, force=True)
    cmds.polyCube(name=name)
    cmds.file(rename=path)
    cmds.file(save=True, type="mayaAscii")
    cmds.file(new=True, force=True)
    return path


def test_import_all_refs_reports_a_failing_reference_once(tmp_path, dialogs):
    broken, good = _reference(tmp_path, "broken"), _reference(tmp_path, "good")
    cmds.file(broken, reference=True, namespace="broken")
    cmds.file(good, reference=True, namespace="good")
    cmds.file(broken, unloadReference=True)
    system_tab.System_Tab().import_all_refs()
    assert dialogs.warning.call_count == 1
    assert "broken.ma" in dialogs.warning.call_args[0][2]
    assert cmds.file(query=True, reference=True) == [broken]
    assert not cmds.referenceQuery("good:good", isNodeReferenced=True)


def test_remove_all_namespaces_from_inside_a_namespace(dialogs):
    cmds.namespace(add="a")
    cmds.namespace(add="a:b")
    cmds.polyCube(name="a:b:cube")
    cmds.namespace(set=":a:b")
    system_tab.System_Tab().remove_all_namespaces()
    assert cmds.objExists(":cube")
    dialogs.information.assert_not_called()

    system_tab.System_Tab().remove_all_namespaces()
    dialogs.information.assert_called_once()


@pytest.mark.parametrize("offset, same", [(0, True), (5, False)])
def test_compare_dagpose_nodes(offset, same):
    joint = cmds.joint(name="jnt")
    cmds.dagPose(joint, save=True, bindPose=True, name="poseA")
    cmds.setAttr(joint + ".translateX", offset)
    cmds.dagPose(joint, save=True, name="poseB")
    assert compare_dagpose_nodes() is same


def test_compare_skincluster_ignores_a_name_that_only_ends_the_same():
    """skinCluster1 must not read its index from x_skinCluster1."""
    other = cmds.joint(name="other")
    cmds.select(clear=True)
    joint = cmds.joint(name="jnt", position=(1, 2, 3))
    first = cmds.rename(_skinned_cube(joint, "geoA"), "skinCluster1")
    cube = cmds.polyCube(name="geoB")[0]
    second = cmds.skinCluster(other, joint, cube, toSelectedBones=True)[0]
    cmds.rename(second, "x_skinCluster1")
    assert compare_skincluster_bindposes() is True
    cmds.setAttr("x_skinCluster1.bindPreMatrix[1]", *([0.0] * 16), type="matrix")
    assert compare_skincluster_bindposes([first, "x_skinCluster1"]) is False


def test_materials_assignment_with_namespaces():
    cmds.namespace(add="hero")
    cube = cmds.polyCube(name="hero:body")[0]
    _assign("hero:skin", cube)
    stage = build_materials_assignment_stage(cube)
    prim = stage.GetPrimAtPath("/hero_body/hero_bodyShape")
    assert prim.HasAPI(UsdShade.MaterialBindingAPI)
    material, _ = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()
    assert material.GetPath() == "/hero_body/Looks/hero_skin"


def test_materials_assignment_faces_are_material_bind_subsets():
    cube = cmds.polyCube(name="body")[0]
    _assign("red", cube + ".f[0:3]")
    _assign("blue", cube + ".f[4:5]")
    stage = build_materials_assignment_stage(cube)
    UsdGeom.Mesh.Define(stage, "/body/bodyShape")
    binding = UsdShade.MaterialBindingAPI(stage.GetPrimAtPath("/body/bodyShape"))
    subsets = {s.GetPrim().GetName(): s for s in binding.GetMaterialBindSubsets()}
    assert {n: list(s.GetIndicesAttr().Get()) for n, s in subsets.items()} == {
        "red": [0, 1, 2, 3], "blue": [4, 5]}
    assert binding.GetMaterialBindSubsetsFamilyType() == UsdGeom.Tokens.nonOverlapping
    for name, subset in subsets.items():
        assert subset.GetPrim().HasAPI(UsdShade.MaterialBindingAPI)
        material, _ = UsdShade.MaterialBindingAPI(subset.GetPrim()).ComputeBoundMaterial()
        assert material.GetPath() == "/body/Looks/" + name


def test_materials_assignment_rejects_meshes_that_share_a_usd_path():
    cmds.namespace(add="hero")
    cubes = [cmds.polyCube(name=name)[0] for name in ("hero:body", "hero_body")]
    with pytest.raises(ValueError, match="hero:body.*hero_body"):
        build_materials_assignment_stage(cmds.group(cubes, name="asset"))


def test_materials_assignment_rejects_materials_that_share_a_usd_name():
    cmds.namespace(add="hero")
    cubes = [cmds.polyCube(name=name)[0] for name in ("one", "two")]
    _assign("hero:skin", cubes[0])
    _assign("hero_skin", cubes[1])
    with pytest.raises(ValueError, match="hero:skin.*hero_skin"):
        build_materials_assignment_stage(cmds.group(cubes, name="asset"))


def test_export_materials_button_warns_about_a_name_clash():
    cmds.namespace(add="hero")
    cubes = [cmds.polyCube(name=name)[0] for name in ("hero:body", "hero_body")]
    cmds.select(cmds.group(cubes, name="asset"))
    tab = usd_tab.USD_Tab()
    with mock.patch.object(usd_tab.cmds, "warning") as warning, \
            mock.patch.object(usd_tab.cmds, "fileDialog2") as dialog:
        tab.export_materials_assignment_btn.click()
    assert "hero:body" in warning.call_args[0][0]
    dialog.assert_not_called()


def _click_export_materials(tmp_path):
    cube = cmds.polyCube(name="body")[0]
    _assign("skin", cube)
    cmds.select(cube)
    path = (tmp_path / "materials.usda").as_posix()
    tab = usd_tab.USD_Tab()
    with mock.patch.object(usd_tab.cmds, "fileDialog2", return_value=[path]):
        tab.export_materials_assignment_btn.click()
    return path


def test_export_materials_button_writes_the_file(tmp_path):
    stage = Usd.Stage.Open(_click_export_materials(tmp_path))
    assert stage.GetPrimAtPath("/body/Looks/skin").IsA(UsdShade.Material)


def test_exported_materials_over_a_character_keep_its_skinning(tmp_path):
    character = Usd.Stage.CreateNew((tmp_path / "character.usda").as_posix())
    UsdSkel.BindingAPI.Apply(UsdGeom.Mesh.Define(character, "/body/bodyShape").GetPrim())
    character.Save()

    composed = Usd.Stage.CreateInMemory()
    composed.GetRootLayer().subLayerPaths = [
        _click_export_materials(tmp_path), character.GetRootLayer().identifier]
    prim = composed.GetPrimAtPath("/body/bodyShape")
    assert prim.HasAPI(UsdShade.MaterialBindingAPI)
    assert prim.HasAPI(UsdSkel.BindingAPI)


@pytest.mark.parametrize("textures, enabled", [
    ({"specular": "D:/spec.png"}, True), ({"diffuse": "D:/diff.png", "specular": ""}, False)])
def test_preview_shader_specular_workflow(textures, enabled):
    shader = build_usd_preview_shader("hero", textures)
    assert bool(cmds.getAttr(shader + ".useSpecularWorkflow")) is enabled
