"""Submit the current Houdini scene to Afanasy."""

import base64
import os
import re
from pathlib import Path
import subprocess
from dataclasses import dataclass


@dataclass(frozen=True)
class SubmissionSettings:
    job_name: str
    hython_path: str
    rop_path: str
    frame_start: int
    frame_end: int
    frame_step: int = 1
    frames_per_task: int = 1
    capacity: int = 800
    priority: int = 80
    is_simulation: bool = False


# setEnv never appends: when the worker already defines the variable, one of the
# two values wins. On Windows that is ours with an afrender built after
# 2025-11-25 (CGRU commit 82f6d2b4b), and the worker's own with an older one.
#
# PATH is deliberately absent: replacing it would wipe out whatever the farm put
# on the worker's own -- including the directory holding Arnold's ai.dll, which
# Windows locates through the DLL search path. The worker's environment is the
# farm's to configure.
#
# PYTHONPATH is not on the list either: it has to extend a farm machine's own
# value, whichever afrender runs there (see with_python_path()), so the farm's
# paths go in the render command.
ALLOWED_ENV_NAMES = frozenset(
    {"SIDEFXLABS", "HOUDINI_PATH", "HOUDINI_OTLSCAN_PATH", "HOUDINI_CGRU_PATH"}
)
ALLOWED_ENV_PREFIXES = (
    "CGRU_",
    "RP_",
    "PUB_",
    "JOB_",
    "AXIOM_",
    "REZ_",
    # HTOA (Arnold for Houdini): HTOA/HTOA_* point at the plugin install and
    # ARNOLD_* at the renderer. Windows upper-cases os.environ keys, hence the
    # case-insensitive match below.
    "HTOA",
    "ARNOLD_",
)
# LICENSE: license servers are the farm's to configure -- a workstation serving
# its own licenses has them set to <port>@localhost, which on a worker would
# point back at the worker itself.
DISALLOWED_ENV_SUBSTRINGS = (
    "KEY",
    "TOKEN",
    "PASSWORD",
    "PASS",
    "SECRET",
    "PASSWD",
    "PWD",
    "CREDENTIAL",
    "AUTH",
    "LICENSE",
)
# Production words that contain one of the substrings above without being secret.
HARMLESS_ENV_WORDS = re.compile(
    r"KEYFRAME|AUTHOR(?!I)|RENDER_?PASS(?:ES)?(?![A-Z])|PASS_NAME")


# Path variables whose names do not end in "PATH". Anything that does end that
# way is covered by the suffix rule below; this set is only for the exceptions
# -- HTOA's MaterialX definitions list being the one that prompted it, plus the
# plugin install folders. Expansion is deliberately not applied to every propagated variable: a
# non-path value that merely happens to contain "~" and to match a file
# relative to the current working directory would otherwise be rewritten.
SHORT_PATH_ENV_NAMES = frozenset(
    {"ARNOLD_MATERIALX_NODE_DEFINITIONS", "HTOA", "HTOA_ROOT", "SIDEFXLABS"}
)


def needs_short_path_expansion(name: str) -> bool:
    """Return True if this variable's value is a path list worth expanding."""
    upper_name = name.upper()
    return upper_name.endswith("PATH") or upper_name in SHORT_PATH_ENV_NAMES


def to_forward_slashes(value: str, platform_name=os.name) -> str:
    """Rewrite Windows backslashes as forward slashes.

    Every path list propagated is consumed by Houdini, Arnold, or Python, all
    of which take forward slashes on Windows, and Houdini authors HOUDINI_PATH
    that way itself. Path.resolve() hands back native separators, which would
    otherwise leave a single value mixing both styles once one entry is
    expanded.
    """
    if platform_name != "nt":
        return value
    return value.replace("\\", "/")


def expand_short_paths(value: str, platform_name=os.name) -> str:
    """Expand Windows 8.3 short path components ("PROGRA~1") to their long form.

    HTOA authors several of its variables from short paths (seen in
    HOUDINI_PATH and ARNOLD_MATERIALX_NODE_DEFINITIONS). Those aliases are
    generated per-volume on the machine that created the directory, so a farm
    worker may resolve one to a different directory, or fail outright when
    8dot3name is disabled on its volumes.

    Only entries that contain "~" *and* exist on disk are rewritten, so
    non-path tokens pass through untouched -- Houdini's "&" (meaning the
    default path) must survive verbatim. Callers apply this only to variables
    :func:`needs_short_path_expansion` accepts.
    """
    if platform_name != "nt" or "~" not in value:
        return value
    expanded = []
    for part in value.split(os.pathsep):
        if "~" in part and os.path.exists(part):
            try:
                expanded.append(str(Path(part).resolve()))
            except OSError:
                expanded.append(part)
        else:
            expanded.append(part)
    return os.pathsep.join(expanded)


# Put on the farm machine's PYTHONPATH by the render command: pipeline packages
# the farm machines do not have on their own PYTHONPATH.
FARM_PYTHON_PATHS = ("C:/RP_APP/show_pipe_infra_transition/common/python/3",)


# Pipeline variables that describe the submitting workstation rather than the
# job: sent to a farm machine they would make it believe it is that workstation
# (RP_WORK_NODE_TYPE=ws, RP_HOST_NAME) or share its PilotPDG session.
# RP_APP_INFO and RP_TMP_DPATH stay allowed: the pipeline's startup code reads
# both, and formats a path from RP_TMP_DPATH without a fallback.
DISALLOWED_ENV_NAMES = frozenset({
    "RP_WORK_NODE_TYPE",
    "RP_HOST_NAME",
    "RP_HOST_DNS_NAME",
    "RP_PILOTPDG_SESSION_ID",
})


def is_allowed_env_var(name: str) -> bool:
    """Return True if the environment variable is approved for farm propagation."""
    upper_name = name.upper()
    if upper_name in DISALLOWED_ENV_NAMES:
        return False
    checked_name = HARMLESS_ENV_WORDS.sub("", upper_name)
    if any(sub in checked_name for sub in DISALLOWED_ENV_SUBSTRINGS):
        return False
    return upper_name in ALLOWED_ENV_NAMES or any(
        upper_name.startswith(prefix) for prefix in ALLOWED_ENV_PREFIXES
    )


def encode_text(value):
    return base64.urlsafe_b64encode(value.encode("utf-8")).decode("ascii")


def decode_text(value):
    return base64.urlsafe_b64decode(value.encode("ascii")).decode("utf-8")


_INTERNAL_ROP_RELATIVE_PATHS = ("render", "filecache/render")


def resolve_rop_node(node, hou_module):
    """Resolve ``node`` to an actual ``hou.RopNode``.

    A ROP node is returned as-is. Some non-ROP nodes do their actual
    writing-to-disk work through an internal child node, confirmed via
    hython against real nodes:

    - File Cache (``filecache::2.0``) has a child ``render`` of type
      ``rop_geometry``.
    - Vellum I/O (``vellumio::2.0``) embeds a File Cache internally, so its
      equivalent child is nested one level deeper at ``filecache/render``.

    Both are ``isinstance(child, hou.RopNode)``. If any of the known
    relative paths resolves to a ROP, that is used. Anything else raises.
    """
    if isinstance(node, hou_module.RopNode):
        return node
    get_child_fn = getattr(node, "node", None)
    if callable(get_child_fn):
        for relative_path in _INTERNAL_ROP_RELATIVE_PATHS:
            resolved = get_child_fn(relative_path)
            if isinstance(resolved, hou_module.RopNode):
                return resolved
    raise ValueError(
        "Select a valid ROP node (hou.RopNode), or a node with an internal "
        "'render' ROP node (e.g. File Cache or Vellum I/O)."
    )


USDRENDER_ROP_DEFAULT_SAVE_DIRECTORY = "$HOUDINI_TEMP_DIR/usd_renders/$RENDERID"


def validate_usdrender_rop_settings(rop):
    """usdrender_rop's "Save to Directory" output must be configured under
    $HIP, not left at Houdini's per-machine temp-directory default --
    confirmed via hython that a fresh usdrender_rop's savetodirectory_directory
    parm defaults to $HOUDINI_TEMP_DIR/usd_renders/$RENDERID, which a farm
    worker on a different machine has no way to find afterward. Only
    enforced while the "Save to Directory" output processor
    (enableoutputprocessor_savetodirectory) is actually enabled -- if it's
    off, this parm doesn't affect where output lands.
    """
    if rop.type().name() != "usdrender_rop":
        return
    enabled_parm = rop.parm("enableoutputprocessor_savetodirectory")
    if enabled_parm is not None and not enabled_parm.eval():
        return
    directory_parm = rop.parm("savetodirectory_directory")
    if directory_parm is None:
        return
    directory = directory_parm.unexpandedString()
    if directory == USDRENDER_ROP_DEFAULT_SAVE_DIRECTORY:
        raise ValueError(
            "usdrender_rop 'Save to Directory' is still at its default "
            f"({USDRENDER_ROP_DEFAULT_SAVE_DIRECTORY}); set it under $HIP."
        )
    if not re.match(r"\$(HIP|\{HIP\})([/\\]|$)", directory):
        raise ValueError(
            f"usdrender_rop 'Save to Directory' must be set under $HIP, got: {directory!r}"
        )


def configure_usdrender_rop_settings(rop):
    """Force usdrender_rop's "Delete Files" to "Always Delete".

    ``deletefiles`` is a string-menu parm, confirmed via hython to have
    tokens ``('intempdir', 'always', 'never')`` -- menu index 1 is
    ``'always'`` ("Always Delete"). Must run before the HIP is saved: the
    farm worker renders from the saved file, not the live in-memory node.
    """
    if rop.type().name() != "usdrender_rop":
        return
    deletefiles_parm = rop.parm("deletefiles")
    if deletefiles_parm is None:
        return
    always_delete_token = deletefiles_parm.parmTemplate().menuItems()[1]
    deletefiles_parm.set(always_delete_token)


def validate_settings(settings, hou_module, is_file=os.path.isfile):
    if not settings.job_name.strip():
        raise ValueError("Job Name is required.")
    if not is_file(settings.hython_path):
        raise ValueError("Hython executable does not exist.")
    if hou_module.hipFile.isNewFile():
        raise ValueError("Use Save As before submitting an untitled HIP file.")
    if settings.frame_start > settings.frame_end:
        raise ValueError("Frame Start must not exceed Frame End.")
    if settings.frame_step <= 0:
        raise ValueError("Frame Step must be greater than zero.")
    if settings.frames_per_task <= 0:
        raise ValueError("Frames per task must be greater than zero.")
    if settings.capacity <= 0:
        raise ValueError("Capacity must be greater than zero.")
    if settings.priority < 0:
        raise ValueError("Job Priority must not be negative.")

    node = hou_module.node(settings.rop_path)
    rop = resolve_rop_node(node, hou_module)
    validate_usdrender_rop_settings(rop)
    return rop


def with_python_path(command, python_path, platform_name=os.name):
    """Prefix ``command`` with a cmd ``set`` of PYTHONPATH, on Windows.

    PYTHONPATH cannot go through block.setEnv(): on a farm machine that defines
    PYTHONPATH itself, an afrender built before 2025-11-25 keeps the machine's
    value and a newer one drops it. Setting it in the cmd.exe that runs the
    command works on both, and %PYTHONPATH% keeps the machine's own entries
    after ours.
    """
    if platform_name != "nt" or not python_path:
        return command
    return f'set "PYTHONPATH={python_path};%PYTHONPATH%" && {command}'


def build_render_command(settings, hip_path, rop_path=None, platform_name=os.name,
                         python_path=None):
    hip = encode_text(hip_path)
    rop = encode_text(rop_path if rop_path is not None else settings.rop_path)
    code = (
        "import base64,hou;"
        "decode=lambda value:base64.urlsafe_b64decode(value).decode('utf-8');"
        f"hip=decode(b'{hip}');rop=decode(b'{rop}');"
        "hou.hipFile.load(hip,suppress_save_prompt=True);"
        "node=hou.node(rop);"
        "assert node is not None,'ROP node not found: '+rop;"
        "assert callable(getattr(node,'render',None)),'Node has no render(): '+rop;"
        f"node.render(frame_range=(@#@,@#@,{settings.frame_step}))"
    )
    hython_path = os.path.normpath(settings.hython_path)
    # list2cmdline() only quotes for spaces; cmd.exe also splits on "&".
    executable = (f'"{hython_path}"' if platform_name == "nt"
                  else subprocess.list2cmdline([hython_path]))
    command = with_python_path(f'{executable} -c "{code}"', python_path, platform_name)
    if platform_name == "nt":
        return f'"{command}"'
    return command


def submit_job(settings, hou_module, af_module, is_file=os.path.isfile):
    rop = validate_settings(settings, hou_module, is_file=is_file)
    configure_usdrender_rop_settings(rop)
    hou_module.hipFile.save()
    hip_path = hou_module.hipFile.path()

    job = af_module.Job(f"{settings.job_name.strip()} - {rop.path()}")
    job.setPriority(settings.priority)

    # Simulation jobs must run as a single task covering the whole frame
    # range -- a sim can't be split into independent per-frame-range tasks
    # since later frames depend on earlier ones having already run. Passing
    # the full range span as "frames per task" guarantees exactly one task
    # regardless of frame_step.
    frames_per_task = settings.frames_per_task
    if settings.is_simulation:
        frames_per_task = settings.frame_end - settings.frame_start + 1

    block = af_module.Block(rop.name(), "hbatch")
    block.setCommand(build_render_command(
        settings, hip_path, rop_path=rop.path(),
        python_path=os.pathsep.join(FARM_PYTHON_PATHS)))
    block.setNumeric(
        settings.frame_start,
        settings.frame_end,
        frames_per_task,
        settings.frame_step,
    )
    block.setCapacity(settings.capacity)

    if callable(getattr(block, "setEnv", None)):
        for env_key, env_val in os.environ.items():
            if is_allowed_env_var(env_key):
                value = str(env_val)
                if needs_short_path_expansion(env_key):
                    value = to_forward_slashes(expand_short_paths(value))
                block.setEnv(env_key, value)

    job.blocks.append(block)
    return job.send()


def session_defaults(hou_module, platform_name=os.name):
    hip_path = hou_module.hipFile.path()
    frame_start, frame_end = hou_module.playbar.playbackRange()
    executable = "hython.exe" if platform_name == "nt" else "hython"
    hfs = hou_module.getenv("HFS") or ""
    if hfs and platform_name == "nt" and os.name == "nt":
        # Path.resolve() resolves against the actual running OS, not
        # platform_name -- on a non-Windows test runner simulating "nt" via
        # platform_name, it would treat "C:/Program Files/..." as a POSIX
        # relative path and prepend the current working directory.
        try:
            hfs = str(Path(hfs).resolve())
        except Exception:
            hfs = os.path.normpath(hfs)
    elif hfs:
        hfs = os.path.normpath(hfs)

    return {
        "job_name": os.path.splitext(os.path.basename(hip_path))[0],
        "hython_path": os.path.join(hfs, "bin", executable),
        "frame_start": int(frame_start),
        "frame_end": int(frame_end),
        "frame_step": 1,
        "frames_per_task": 1,
        "capacity": 800,
        "priority": 80,
    }


_dialog_class_cache = {}


def _create_dialog_class(QtWidgets, hou_module, QtCore=None):
    if QtCore is None:
        try:
            from hutil.Qt import QtCore
        except ImportError:
            try:
                from PySide2 import QtCore
            except ImportError:
                try:
                    from PySide6 import QtCore
                except ImportError:
                    QtCore = None

    cache_key = (id(QtWidgets), id(hou_module))
    if cache_key in _dialog_class_cache:
        return _dialog_class_cache[cache_key]

    class AfanasySubmitterDialog(QtWidgets.QWidget):
        def __init__(self, parent=None):
            super().__init__(parent)
            if hasattr(self, "setProperty"):
                self.setProperty("houdiniStyle", True)
            self.resize(360, 280)
            defaults = session_defaults(hou_module)
            self.setWindowTitle("Afanasy Submitter")

            self.job_name_edit = QtWidgets.QLineEdit(defaults["job_name"])
            self.hython_edit = QtWidgets.QLineEdit(defaults["hython_path"])
            self.rop_edit = QtWidgets.QLineEdit()
            self.rop_edit.setReadOnly(True)
            self.use_selected_rop = QtWidgets.QCheckBox("Use Selected ROP")
            self.simulation_checkbox = QtWidgets.QCheckBox("Simulation")

            self.frame_start_spin = self._spin(
                -1_000_000, 1_000_000, defaults["frame_start"]
            )
            self.frame_end_spin = self._spin(
                -1_000_000, 1_000_000, defaults["frame_end"]
            )
            self.frame_step_spin = self._spin(
                1, 1_000_000, defaults["frame_step"]
            )
            self.frames_per_task_spin = self._spin(
                1, 1_000_000, defaults["frames_per_task"]
            )
            self.capacity_spin = self._spin(
                1, 1_000_000, defaults["capacity"]
            )
            self.priority_spin = self._spin(
                0, 1_000_000, defaults["priority"]
            )

            hython_button = QtWidgets.QPushButton("Browse")
            self.rop_button = QtWidgets.QPushButton("Browse")
            self.submit_button = QtWidgets.QPushButton("Submit")
            hython_button.clicked.connect(self._browse_hython)
            self.rop_button.clicked.connect(self._browse_rop)
            self.submit_button.clicked.connect(self._on_submit)
            self.simulation_checkbox.toggled.connect(self._on_simulation_toggled)
            self.use_selected_rop.toggled.connect(self._on_use_selected_rop_toggled)

            form = QtWidgets.QFormLayout(self)
            form.addRow("Job Name", self.job_name_edit)
            form.addRow("Hython", self._path_row(self.hython_edit, hython_button))
            form.addRow("ROP Node", self._path_row(self.rop_edit, self.rop_button))
            form.addRow(self.use_selected_rop)
            form.addRow(self.simulation_checkbox)
            form.addRow("Frame Start", self.frame_start_spin)
            form.addRow("Frame End", self.frame_end_spin)
            form.addRow("Frame Step", self.frame_step_spin)
            form.addRow("Frames per task", self.frames_per_task_spin)
            form.addRow("Capacity", self.capacity_spin)
            form.addRow("Job Priority", self.priority_spin)
            form.addRow(self.submit_button)

        @staticmethod
        def _spin(minimum, maximum, value):
            spin = QtWidgets.QSpinBox()
            spin.setRange(minimum, maximum)
            spin.setValue(value)
            return spin

        @staticmethod
        def _path_row(line_edit, button):
            container = QtWidgets.QWidget()
            layout = QtWidgets.QHBoxLayout(container)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(line_edit)
            layout.addWidget(button)
            return container

        def _browse_hython(self):
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self, "Select hython", self.hython_edit.text()
            )
            if path:
                self.hython_edit.setText(path)

        def _browse_rop(self):
            path = hou_module.ui.selectNode(
                title="Select ROP Node",
                node_type_filter=hou_module.nodeTypeFilter.Rop,
            )
            if path:
                self.rop_edit.setText(path)

        def _on_simulation_toggled(self, checked):
            self.frames_per_task_spin.setEnabled(not checked)

        def _on_use_selected_rop_toggled(self, checked):
            self.rop_edit.setEnabled(not checked)
            self.rop_button.setEnabled(not checked)

        def _settings_from_fields(self):
            rop_path = self.rop_edit.text()
            if self.use_selected_rop.isChecked():
                selected = hou_module.selectedNodes()
                if len(selected) != 1:
                    raise ValueError("Select exactly one node in Houdini.")
                rop_path = resolve_rop_node(selected[0], hou_module).path()
            return SubmissionSettings(
                job_name=self.job_name_edit.text(),
                hython_path=self.hython_edit.text(),
                rop_path=rop_path,
                frame_start=self.frame_start_spin.value(),
                frame_end=self.frame_end_spin.value(),
                frame_step=self.frame_step_spin.value(),
                frames_per_task=self.frames_per_task_spin.value(),
                capacity=self.capacity_spin.value(),
                priority=self.priority_spin.value(),
                is_simulation=self.simulation_checkbox.isChecked(),
            )

        def _on_submit(self):
            self.submit_button.setEnabled(False)
            try:
                import af

                settings = self._settings_from_fields()
                validate_settings(settings, hou_module)
                choice = hou_module.ui.displayMessage(
                    "Save the current HIP file and submit to Afanasy?\n\n"
                    + hou_module.hipFile.path(),
                    buttons=("OK", "Cancel"),
                    default_choice=1,
                    close_choice=1,
                    title="Save and Submit",
                )
                if choice != 0:
                    return
                status, data = submit_job(settings, hou_module, af)
                if not status:
                    raise RuntimeError(f"Afanasy submission failed: {data}")
                hou_module.ui.displayMessage(
                    f"Afanasy job submitted: {settings.job_name}"
                )
            except Exception as exc:
                hou_module.ui.displayMessage(
                    str(exc), severity=hou_module.severityType.Error
                )
            finally:
                self.submit_button.setEnabled(True)

        def closeEvent(self, event):
            global _dialog
            _dialog = None
            try:
                self.setParent(None)
            except Exception:
                pass
            if hasattr(event, "accept"):
                event.accept()

    _dialog_class_cache[cache_key] = AfanasySubmitterDialog
    return AfanasySubmitterDialog


_dialog = None


def _get_qt():
    for mod_name in ("hutil.Qt", "PySide2", "PySide6"):
        try:
            mod = __import__(mod_name, fromlist=["QtWidgets", "QtCore"])
            qt_widgets = getattr(mod, "QtWidgets", None)
            qt_core = getattr(mod, "QtCore", None)
            if qt_widgets is not None:
                return qt_widgets, qt_core
        except ImportError:
            pass
    raise ImportError("Neither hutil.Qt, PySide2, nor PySide6 could be imported.")


def _get_qt_widgets():
    QtWidgets, _ = _get_qt()
    return QtWidgets


def show(parent=None):
    global _dialog

    import hou

    QtWidgets, QtCore = _get_qt()

    if _dialog is None:
        dialog_class = _create_dialog_class(QtWidgets, hou, QtCore)
        _dialog = dialog_class(parent=parent)
        if parent is not None and QtCore is not None:
            flag_ns = getattr(
                getattr(QtCore, "Qt", None), "WindowType", getattr(QtCore, "Qt", None)
            )
            window_flag = getattr(flag_ns, "Window", None)
            if window_flag is not None and hasattr(_dialog, "setWindowFlags"):
                _dialog.setWindowFlags(window_flag)

    _dialog.show()
    _dialog.raise_()
    return _dialog
