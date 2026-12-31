"""Tests for the Nuke Afanasy submitter.

The submission logic runs against fake ``nuke`` and ``af`` modules, so plain
Python is enough. The dialog tests need PySide6 and a QApplication and are
skipped otherwise; run them inside Nuke with ``Nuke --tg run_tests.py``.
"""

import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

PACKAGE_PARENT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PACKAGE_PARENT not in sys.path:
    sys.path.insert(0, PACKAGE_PARENT)

from chd_nuke.afanasy_submitter import (  # noqa: E402
    FARM_PYTHON_PATHS,
    SubmissionSettings,
    _create_dialog_class,
    build_render_command,
    default_write_names,
    expand_short_paths,
    farm_environment,
    is_allowed_env_var,
    list_write_nodes,
    session_defaults,
    submit_job,
    validate_settings,
    with_python_path,
    write_frame_range,
)


class FakeKnob:
    def __init__(self, value):
        self._value = value

    def value(self):
        return self._value


class FakeNode:
    def __init__(self, full_name, cls="Write", selected=False, disabled=False,
                 limit=None, file="D:/out/a.%04d.exr", file_type="exr", render_order=1.0):
        self._full_name = full_name
        self._cls = cls
        self._selected = selected
        self._knobs = {"disable": FakeKnob(disabled)}
        if cls == "Write":
            self._knobs["use_limit"] = FakeKnob(limit is not None)
            first, last = limit or (1, 1)
            self._knobs["first"] = FakeKnob(first)
            self._knobs["last"] = FakeKnob(last)
            self._knobs["file"] = FakeKnob(file)
            self._knobs["file_type"] = FakeKnob(file_type)
            self._knobs["render_order"] = FakeKnob(render_order)

    def fullName(self):
        return self._full_name

    def Class(self):
        return self._cls

    def isSelected(self):
        return self._selected

    def knobs(self):
        return self._knobs

    def __getitem__(self, name):
        return self._knobs[name]


class FakeRoot:
    def __init__(self, name, first=1, last=100):
        self._name = name
        self._knobs = {"first_frame": FakeKnob(first), "last_frame": FakeKnob(last)}

    def name(self):
        return self._name

    def __getitem__(self, name):
        return self._knobs[name]


class FakeNuke:
    __name__ = "nuke"
    EXE_PATH = "D:/Programs/Nuke17.0v1/Nuke17.0.exe"

    def __init__(self, nodes=(), script="D:/shots/sh010/comp_v001.nk", nukex=False,
                 first=1, last=100):
        self._nodes = list(nodes)
        self._root = FakeRoot(script, first, last)
        self.env = {"nukex": nukex}
        self.saved = 0
        self.ask_answer = True
        self.messages = []
        self.current_group = None

    def allNodes(self, filter=None, group=None, recurseGroups=False):
        # Mirrors Nuke 17: without ``group`` only the current group is listed,
        # and a class filter stops recursion into groups.
        if group is None and self.current_group is not None:
            return [n for n in self._nodes if n.fullName().startswith(self.current_group + ".")]
        if filter is not None:
            return [n for n in self._nodes if n.Class() == filter and "." not in n.fullName()]
        if recurseGroups:
            return list(self._nodes)
        return [n for n in self._nodes if "." not in n.fullName()]

    def toNode(self, name):
        return next((n for n in self._nodes if n.fullName() == name), None)

    def root(self):
        return self._root

    def scriptSave(self):
        self.saved += 1

    def ask(self, _text):
        return self.ask_answer

    def message(self, text):
        self.messages.append(text)


class FakeJob:
    def __init__(self, name, send_result):
        self.name = name
        self.priority = None
        self.blocks = []
        self._send_result = send_result

    def setPriority(self, priority):
        self.priority = priority

    def send(self):
        return self._send_result


class FakeBlock:
    def __init__(self, name, service):
        self.name = name
        self.service = service
        self.env = {}
        self.depend_mask = None

    def setCommand(self, command):
        self.command = command

    def setNumeric(self, start, end, per_task, step):
        self.numeric = (start, end, per_task, step)

    def setCapacity(self, capacity):
        self.capacity = capacity

    def setEnv(self, name, value):
        self.env[name] = value

    def setDependMask(self, mask):
        self.depend_mask = mask


class FakeAf:
    last_job = None
    send_result = (True, {"id": 7})
    Block = FakeBlock

    @classmethod
    def Job(cls, name):
        cls.last_job = FakeJob(name, cls.send_result)
        return cls.last_job


def make_settings(**overrides):
    values = dict(
        job_name="comp_v001",
        nuke_path="D:/Programs/Nuke17.0v1/Nuke17.0.exe",
        write_names=("Write1",),
        frame_start=1,
        frame_end=100,
    )
    values.update(overrides)
    return SubmissionSettings(**values)


def make_nuke():
    return FakeNuke([
        FakeNode("Write1", selected=False),
        FakeNode("Write2", disabled=True),
        FakeNode("Group1.WriteFG", limit=(10, 20)),
        FakeNode("Blur1", cls="Blur"),
    ])


class EnvironmentTests(unittest.TestCase):
    def test_allowed_names_and_prefixes(self):
        for name in ("NUKE_PATH", "nuke_path", "OFX_PLUGIN_PATH", "OCIO",
                     "CGRU_LOCATION", "JOB_ROOT", "REZ_USED"):
            self.assertTrue(is_allowed_env_var(name), name)

    def test_pythonpath_is_not_sent_through_setenv(self):
        # afrender cannot override a farm machine's own PYTHONPATH; it goes in
        # the render command instead.
        self.assertFalse(is_allowed_env_var("PYTHONPATH"))

    def test_system_path_and_unrelated_vars_are_not_sent(self):
        for name in ("PATH", "Path", "HOME", "TEMP", "HOUDINI_PATH"):
            self.assertFalse(is_allowed_env_var(name), name)

    def test_variables_nuke_adds_to_its_own_process_are_not_sent(self):
        # Observed in a running Nuke 17.0v1 but absent from the shell it started from.
        for name in ("NUKE_R_2026_0218", "NUKE_TEMP_DIR", "FN_ENT_DISABLE_SYSTEM_LOCK"):
            self.assertFalse(is_allowed_env_var(name), name)

    def test_workstation_specific_pipeline_variables_are_not_sent(self):
        for name in ("RP_WORK_NODE_TYPE", "RP_HOST_NAME", "RP_HOST_DNS_NAME",
                     "RP_PILOTPDG_SESSION_ID", "rp_host_name"):
            self.assertFalse(is_allowed_env_var(name), name)
        # The rest of the RP_ prefix still goes -- the pipeline's startup code
        # reads RP_APP_INFO and RP_TMP_DPATH.
        for name in ("RP_JOB_INFO", "RP_SHOW_INFO", "RP_APP_DPATH", "RP_SITE_SNAME",
                     "RP_APP_INFO", "RP_TMP_DPATH"):
            self.assertTrue(is_allowed_env_var(name), name)

    def test_license_servers_are_left_to_the_farm(self):
        for name in ("foundry_LICENSE", "JOB_LICENSE_SERVER", "REZ_LICENSE"):
            self.assertFalse(is_allowed_env_var(name), name)

    def test_sensitive_names_are_never_sent(self):
        for name in ("JOB_API_KEY", "CGRU_TOKEN", "JOB_PASSWORD", "CGRU_SECRET",
                     "REZ_AUTH", "REZ_PASS", "JOB_DB_PASS", "JOB_APIKEY", "RP_AUTHTOKEN",
                     "JOB_AUTHORIZATION", "JOB_RENDER_PASSWORD", "PUB_AUTHOR_TOKEN"):
            self.assertFalse(is_allowed_env_var(name), name)

    def test_production_words_are_not_mistaken_for_secrets(self):
        for name in ("JOB_RENDER_PASS", "RP_RENDERPASS", "RP_PASS_NAME", "RP_KEYFRAME",
                     "PUB_AUTHOR"):
            self.assertTrue(is_allowed_env_var(name), name)

    def test_path_lists_use_forward_slashes_on_windows(self):
        env = farm_environment(
            {"NUKE_PATH": "D:\\tools\\nuke;D:\\shared", "JOB_NAME": "a\\b"},
            platform_name="nt",
        )
        self.assertEqual(env["NUKE_PATH"], "D:/tools/nuke;D:/shared")
        self.assertEqual(env["JOB_NAME"], "a\\b")

    def test_farm_environment_filters(self):
        env = farm_environment({"PATH": "C:/x", "NUKE_PATH": "D:/t", "HOME": "C:/u"},
                               platform_name="posix")
        self.assertEqual(env, {"NUKE_PATH": "D:/t"})

    def test_expand_short_paths_is_noop_off_windows(self):
        self.assertEqual(expand_short_paths("C:/PROGRA~1", platform_name="posix"),
                         "C:/PROGRA~1")

    def test_expand_short_paths_keeps_missing_entries(self):
        self.assertEqual(
            expand_short_paths("Z:/NOPE~1/x;D:/plain", platform_name="nt"),
            "Z:/NOPE~1/x;D:/plain",
        )

    def test_expand_short_paths_resolves_real_short_path(self):
        if os.name != "nt":
            self.skipTest("8.3 short paths only exist on Windows")
        import ctypes
        long_path = os.path.dirname(os.path.abspath(__file__))
        buffer = ctypes.create_unicode_buffer(1024)
        ctypes.windll.kernel32.GetShortPathNameW(long_path, buffer, 1024)
        if "~" not in buffer.value:
            self.skipTest("no 8.3 alias for this directory")
        self.assertEqual(os.path.normcase(expand_short_paths(buffer.value, "nt")),
                         os.path.normcase(long_path))


class WriteNodeTests(unittest.TestCase):
    def test_list_write_nodes_includes_writes_inside_groups(self):
        names = [n.fullName() for n in list_write_nodes(make_nuke())]
        self.assertEqual(names, ["Write1", "Write2", "Group1.WriteFG"])

    def test_every_write_is_listed_when_opened_inside_a_group(self):
        nuke = make_nuke()
        nuke.current_group = "Group1"
        self.assertEqual([n.fullName() for n in list_write_nodes(nuke)],
                         ["Write1", "Write2", "Group1.WriteFG"])

    def test_default_is_selected_writes(self):
        nuke = FakeNuke([FakeNode("Write1"), FakeNode("Write2", selected=True)])
        self.assertEqual(default_write_names(nuke), ("Write2",))

    def test_default_without_selection_is_every_enabled_write(self):
        self.assertEqual(default_write_names(make_nuke()), ("Write1", "Group1.WriteFG"))

    def test_write_frame_range_uses_limit_when_enabled(self):
        self.assertEqual(write_frame_range(FakeNode("W", limit=(10, 20)), 1, 100), (10, 20))
        self.assertEqual(write_frame_range(FakeNode("W"), 1, 100), (1, 100))


class ValidationTests(unittest.TestCase):
    def assertInvalid(self, message, settings, nuke=None):
        with self.assertRaises(ValueError) as ctx:
            validate_settings(settings, nuke or make_nuke(), is_file=lambda _: True)
        self.assertIn(message, str(ctx.exception))

    def test_valid_settings_return_the_write_nodes(self):
        writes = validate_settings(make_settings(write_names=("Write1", "Group1.WriteFG"),
                                                 write_range_names=("Group1.WriteFG",)),
                                   make_nuke(), is_file=lambda _: True)
        self.assertEqual([w.fullName() for w in writes], ["Write1", "Group1.WriteFG"])

    def test_errors(self):
        self.assertInvalid("Job Name", make_settings(job_name="  "))
        self.assertInvalid("at least one Write", make_settings(write_names=()))
        self.assertInvalid("Frame Start", make_settings(frame_start=5, frame_end=1))
        self.assertInvalid("Frame Step", make_settings(frame_step=0))
        self.assertInvalid("Frames per task", make_settings(frames_per_task=0))
        self.assertInvalid("Capacity", make_settings(capacity=0))
        self.assertInvalid("Priority", make_settings(priority=-1))
        self.assertInvalid("not found", make_settings(write_names=("Nope",)))
        self.assertInvalid("not found", make_settings(write_names=("Blur1",)))
        self.assertInvalid("disabled", make_settings(write_names=("Write2",)))

    def test_missing_executable(self):
        with self.assertRaises(ValueError) as ctx:
            validate_settings(make_settings(), make_nuke(), is_file=lambda _: False)
        self.assertIn("executable", str(ctx.exception))

    def test_untitled_script(self):
        nuke = make_nuke()
        nuke._root = FakeRoot("Root")
        self.assertInvalid("Save the script", make_settings(), nuke)

    def test_empty_write_limit_range(self):
        nuke = FakeNuke([FakeNode("Write1", limit=(20, 10))])
        self.assertInvalid("range is empty",
                           make_settings(write_range_names=("Write1",)), nuke)

    def test_job_range_outside_the_write_limit_is_rejected(self):
        # Nuke refuses to render frames outside Limit to Range, even with -F.
        nuke = FakeNuke([FakeNode("Write1", limit=(10, 20))])
        self.assertInvalid("Limit to Range", make_settings(frame_start=1, frame_end=100), nuke)
        self.assertInvalid("Limit to Range", make_settings(frame_start=10, frame_end=21), nuke)

    def test_job_range_inside_the_write_limit_is_accepted(self):
        nuke = FakeNuke([FakeNode("Write1", limit=(10, 20))])
        validate_settings(make_settings(frame_start=12, frame_end=15), nuke,
                          is_file=lambda _: True)

    def test_non_ascii_paths_are_rejected_on_windows(self):
        # afrender hands the command to Windows in the worker's ANSI code page.
        nuke = FakeNuke([FakeNode("Write1")], script="D:/shots/場景/comp.nk")
        with self.assertRaises(ValueError) as ctx:
            validate_settings(make_settings(), nuke, is_file=lambda _: True, platform_name="nt")
        self.assertIn("ASCII", str(ctx.exception))
        validate_settings(make_settings(), nuke, is_file=lambda _: True, platform_name="posix")
        with self.assertRaises(ValueError):
            validate_settings(make_settings(nuke_path="D:/軟體/Nuke17.0.exe"), make_nuke(),
                              is_file=lambda _: True, platform_name="nt")

    def test_writes_are_found_from_inside_a_group(self):
        nuke = make_nuke()
        nuke.current_group = "Group1"
        writes = validate_settings(make_settings(), nuke, is_file=lambda _: True)
        self.assertEqual([w.fullName() for w in writes], ["Write1"])


class CommandTests(unittest.TestCase):
    def test_windows_command_is_wrapped_for_cmd_exe(self):
        command = build_render_command(
            make_settings(nuke_path="C:/Program Files/Nuke17.0v1/Nuke17.0.exe", frame_step=2),
            "D:/shots/sh 010/comp.nk", "Group1.WriteFG", platform_name="nt")
        self.assertTrue(command.startswith('""'))
        self.assertTrue(command.endswith('"'))
        inner = command[1:-1]
        exe = os.path.normpath("C:/Program Files/Nuke17.0v1/Nuke17.0.exe")
        script = os.path.normpath("D:/shots/sh 010/comp.nk")
        self.assertEqual(
            inner, f'"{exe}" -x -X Group1.WriteFG -F @#@-@#@x2 "{script}"')

    def test_python_path_is_set_inside_the_outer_quotes(self):
        command = build_render_command(make_settings(), "D:/a.nk", "Write1",
                                       platform_name="nt", python_path="C:/RP_APP/py")
        self.assertTrue(command.startswith('"set "PYTHONPATH=C:/RP_APP/py;%PYTHONPATH%" && '))
        self.assertTrue(command.endswith('"'))

    def test_with_python_path(self):
        self.assertEqual(with_python_path("run -x", "C:/a;C:/b", platform_name="nt"),
                         'set "PYTHONPATH=C:/a;C:/b;%PYTHONPATH%" && run -x')
        self.assertEqual(with_python_path("run -x", "", platform_name="nt"), "run -x")
        self.assertEqual(with_python_path("run -x", "/a", platform_name="posix"), "run -x")

    def test_farm_python_path(self):
        self.assertEqual(FARM_PYTHON_PATHS, ("C:/RP_APP/show_pipe_infra_transition/common/python/3",))

    def test_ampersand_in_paths_survives_cmd_exe(self):
        if os.name != "nt":
            self.skipTest("cmd.exe only exists on Windows")
        with tempfile.TemporaryDirectory() as root:
            folder = os.path.join(root, "R&D")
            os.mkdir(folder)
            fake_nuke = os.path.join(folder, "nuke.cmd")
            with open(fake_nuke, "w") as handle:
                handle.write("@echo ARGS %*\n")
            script = os.path.join(folder, "comp.nk")
            command = build_render_command(make_settings(nuke_path=fake_nuke), script, "Write1",
                                           python_path="C:/py")
            output = subprocess.run(f"cmd.exe /c {command}", capture_output=True, text=True).stdout
        self.assertIn(f'-X Write1 -F @#@-@#@x1 "{script}"', output)

    def test_nukex_flag(self):
        command = build_render_command(make_settings(use_nukex=True), "D:/a.nk", "Write1",
                                       platform_name="posix")
        self.assertIn(" -x --nukex -i -X Write1 ", command)
        self.assertFalse(command.startswith('"'))


class SubmitTests(unittest.TestCase):
    def setUp(self):
        FakeAf.send_result = (True, {"id": 7})

    def test_submit_builds_one_block_per_write(self):
        nuke = make_nuke()
        settings = make_settings(write_names=("Write1", "Group1.WriteFG"), frame_step=2,
                                 frames_per_task=5, capacity=500, priority=60,
                                 write_range_names=("Group1.WriteFG",))
        result = submit_job(settings, nuke, FakeAf, is_file=lambda _: True,
                            environ={"NUKE_PATH": "D:/t", "PATH": "C:/x",
                                     "PYTHONPATH": "D:/workstation"})

        self.assertEqual(result, (True, {"id": 7}))
        self.assertEqual(nuke.saved, 1)
        job = FakeAf.last_job
        self.assertEqual(job.name, "comp_v001")
        self.assertEqual(job.priority, 60)
        self.assertEqual([b.name for b in job.blocks], ["Write1", "Group1.WriteFG"])
        self.assertEqual({b.service for b in job.blocks}, {"nuke"})
        self.assertEqual(job.blocks[0].numeric, (1, 100, 5, 2))
        self.assertEqual(job.blocks[1].numeric, (10, 20, 5, 2))   # Write's own range
        self.assertEqual(job.blocks[1].capacity, 500)
        self.assertIn("-X Group1.WriteFG", job.blocks[1].command)
        self.assertEqual(job.blocks[0].env, {"NUKE_PATH": "D:/t"})
        if os.name == "nt":
            for block in job.blocks:
                self.assertIn('set "PYTHONPATH=C:/RP_APP/show_pipe_infra_transition/common/python/3;%PYTHONPATH%" && ',
                              block.command)

    def test_write_range_is_chosen_per_write(self):
        nuke = FakeNuke([FakeNode("WriteA", limit=(10, 20)),
                         FakeNode("WriteB", limit=(1, 100)),
                         FakeNode("WriteC")])
        settings = make_settings(write_names=("WriteA", "WriteB", "WriteC"),
                                 frame_start=5, frame_end=50,
                                 write_range_names=("WriteA", "WriteC"))
        submit_job(settings, nuke, FakeAf, is_file=lambda _: True, environ={})
        # WriteA uses its own range, WriteB was left on the job range, and
        # WriteC has no Limit to Range so its option falls back to the job range.
        self.assertEqual([b.numeric[:2] for b in FakeAf.last_job.blocks],
                         [(10, 20), (5, 50), (5, 50)])

    def test_movie_writes_render_in_a_single_task(self):
        nuke = FakeNuke([FakeNode("Mov", file="D:/out/a.mov", file_type="mov"),
                         FakeNode("Mp4", file="D:/out/a.MP4", file_type=" "),
                         FakeNode("Mxf", file="[value root.name].out", file_type="mxf"),
                         FakeNode("Exr")])
        submit_job(make_settings(write_names=("Mov", "Mp4", "Mxf", "Exr"), frame_start=11,
                                 frame_end=20, frames_per_task=2),
                   nuke, FakeAf, is_file=lambda _: True, environ={})
        self.assertEqual([b.numeric for b in FakeAf.last_job.blocks],
                         [(11, 20, 10, 1), (11, 20, 10, 1), (11, 20, 10, 1), (11, 20, 2, 1)])

    def test_later_render_order_waits_for_earlier_writes(self):
        nuke = FakeNuke([FakeNode("Final", render_order=2.0),
                         FakeNode("Pre1", render_order=1.0),
                         FakeNode("Pre10", render_order=2.0),
                         FakeNode("G.Pre", render_order=1.0)])
        submit_job(make_settings(write_names=("Final", "Pre1", "Pre10", "G.Pre")),
                   nuke, FakeAf, is_file=lambda _: True, environ={})
        waits_for = {
            block.name: [other.name for other in FakeAf.last_job.blocks
                         if block.depend_mask and re.fullmatch(block.depend_mask, other.name)]
            for block in FakeAf.last_job.blocks}
        self.assertEqual(waits_for, {"Final": ["Pre1", "G.Pre"], "Pre1": [],
                                     "Pre10": ["Pre1", "G.Pre"], "G.Pre": []})

    def test_validation_failure_does_not_save(self):
        nuke = make_nuke()
        with self.assertRaises(ValueError):
            submit_job(make_settings(write_names=()), nuke, FakeAf, is_file=lambda _: True)
        self.assertEqual(nuke.saved, 0)

    def test_block_without_setenv(self):
        class NoEnvBlock(FakeBlock):
            setEnv = None

        class NoEnvAf(FakeAf):
            Block = NoEnvBlock

        submit_job(make_settings(), make_nuke(), NoEnvAf, is_file=lambda _: True,
                   environ={"NUKE_PATH": "D:/t"})
        self.assertEqual(NoEnvAf.last_job.blocks[0].env, {})


class SessionDefaultsTests(unittest.TestCase):
    def test_defaults_follow_the_running_nuke(self):
        nuke = FakeNuke([FakeNode("Write1")], nukex=True, first=1001, last=1100)
        defaults = session_defaults(nuke)
        self.assertEqual(defaults["job_name"], "comp_v001")
        self.assertEqual(defaults["nuke_path"], os.path.normpath(FakeNuke.EXE_PATH))
        # NukeX takes an interactive license on the farm, so it is never on by default.
        self.assertFalse(defaults["use_nukex"])
        self.assertEqual(defaults["write_range_names"], ())
        self.assertEqual(defaults["write_names"], ("Write1",))
        self.assertEqual((defaults["frame_start"], defaults["frame_end"]), (1001, 1100))


def _qt():
    try:
        from PySide6 import QtCore, QtWidgets
    except ImportError:
        return None
    if QtWidgets.QApplication.instance() is None:
        return None
    return QtWidgets, QtCore


@unittest.skipIf(_qt() is None, "needs PySide6 and a running QApplication")
class DialogTests(unittest.TestCase):
    def make_dialog(self, nuke):
        QtWidgets, QtCore = _qt()
        return _create_dialog_class(QtWidgets, QtCore, nuke)()

    def column(self, dialog, column):
        table = dialog.write_table
        return [table.item(row, column) for row in range(table.rowCount())]

    def test_write_table_defaults(self):
        _, QtCore = _qt()
        dialog = self.make_dialog(make_nuke())
        self.assertEqual([i.text() for i in self.column(dialog, 0)],
                         ["Write1", "Write2  (disabled)", "Group1.WriteFG"])
        self.assertEqual(dialog._checked_write_names(), ("Write1", "Group1.WriteFG"))
        # Only the Write with Limit to Range can use its own range, and does by default.
        options = self.column(dialog, 1)
        editable = QtCore.Qt.ItemFlag.ItemIsUserCheckable
        self.assertEqual([bool(i.flags() & editable) for i in options], [False, False, True])
        self.assertEqual(dialog._write_range_names(), ("Group1.WriteFG",))
        self.assertEqual([i.text() for i in self.column(dialog, 2)],
                         ["1-100", "1-100", "10-20"])

    def test_range_column_follows_the_option_and_the_job_range(self):
        _, QtCore = _qt()
        dialog = self.make_dialog(make_nuke())
        self.column(dialog, 1)[2].setCheckState(QtCore.Qt.CheckState.Unchecked)
        self.assertEqual(self.column(dialog, 2)[2].text(), "1-100")
        dialog.frame_end_spin.setValue(48)
        self.assertEqual([i.text() for i in self.column(dialog, 2)],
                         ["1-48", "1-48", "1-48"])

    def test_settings_from_fields(self):
        _, QtCore = _qt()
        dialog = self.make_dialog(make_nuke())
        self.column(dialog, 0)[0].setCheckState(QtCore.Qt.CheckState.Unchecked)
        self.column(dialog, 1)[2].setCheckState(QtCore.Qt.CheckState.Unchecked)
        dialog.nukex_checkbox.setChecked(True)
        dialog.frame_step_spin.setValue(3)
        settings = dialog._settings_from_fields()
        self.assertEqual(settings.write_names, ("Group1.WriteFG",))
        self.assertEqual(settings.write_range_names, ())
        self.assertTrue(settings.use_nukex)
        self.assertEqual(settings.frame_step, 3)

    def test_write_changes_show_up_when_the_window_is_activated(self):
        _, QtCore = _qt()
        nuke = make_nuke()
        dialog = self.make_dialog(nuke)
        self.column(dialog, 0)[0].setCheckState(QtCore.Qt.CheckState.Unchecked)
        nuke._nodes[2]._knobs["last"] = FakeKnob(30)
        nuke._nodes.append(FakeNode("WriteNew", limit=(5, 6)))
        QtCore.QCoreApplication.sendEvent(
            dialog, QtCore.QEvent(QtCore.QEvent.Type.WindowActivate))
        self.assertEqual([i.text() for i in self.column(dialog, 2)],
                         ["1-100", "1-100", "10-30", "5-6"])
        self.assertEqual(dialog._checked_write_names(), ("Group1.WriteFG",))
        self.assertEqual(dialog._write_range_names(), ("Group1.WriteFG", "WriteNew"))

    def test_show_replaces_the_open_window(self):
        from chd_nuke import afanasy_submitter
        nuke = make_nuke()
        with mock.patch.dict(sys.modules, {"nuke": nuke}):
            first = afanasy_submitter.show()
            nuke._root = FakeRoot("D:/shots/sh020/other_v002.nk", 5, 6)
            second = afanasy_submitter.show()
        self.addCleanup(second.close)
        self.assertFalse(first.isVisible())
        self.assertEqual(second.job_name_edit.text(), "other_v002")
        self.assertEqual(second.frame_start_spin.value(), 5)

    def test_replaced_windows_do_not_pile_up_in_the_main_window(self):
        from chd_nuke import afanasy_submitter
        QtWidgets, QtCore = _qt()
        main_window = QtWidgets.QWidget()
        with mock.patch.dict(sys.modules, {"nuke": make_nuke()}), \
                mock.patch.object(afanasy_submitter, "_main_window", return_value=main_window):
            windows = [afanasy_submitter.show() for _ in range(3)]
        self.addCleanup(windows[-1].close)
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        self.assertEqual(main_window.children(), [windows[-1]])

    def test_submit_reports_validation_errors(self):
        nuke = make_nuke()
        dialog = self.make_dialog(nuke)
        dialog.job_name_edit.setText("")
        with mock.patch.dict(sys.modules, {"af": FakeAf}):
            dialog._on_submit()
        self.assertTrue(any("Job Name" in m for m in nuke.messages))
        self.assertTrue(dialog.submit_button.isEnabled())


if __name__ == "__main__":
    unittest.main()
