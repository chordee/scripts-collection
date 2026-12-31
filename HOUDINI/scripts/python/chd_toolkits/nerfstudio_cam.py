"""Nerfstudio ``transforms.json`` → Houdini animated camera."""

import json
import math
import os
import re
from typing import Any, Dict, Optional, Sequence, Tuple

import hou


_DEFAULT_SUBNET_NAME = "NeRF_Import"


def _notify(message: str) -> None:
    """Show ``message`` via ``hou.ui`` if available; otherwise print to stdout.

    ``hou.ui`` is missing in headless hython / batch contexts, so the bare
    ``hou.ui.displayMessage`` call would crash with ``AttributeError``.
    """
    ui = getattr(hou, "ui", None)
    if ui is not None and hasattr(ui, "displayMessage"):
        ui.displayMessage(message)
    else:
        print(message)


def _get_frame_num(frame_data: Dict[str, Any]) -> int:
    """Extract the integer frame number embedded in ``frame_data['file_path']``."""
    stem = os.path.splitext(os.path.basename(frame_data["file_path"]))[0]
    numbers = re.findall(r"\d+", stem)
    return int(numbers[-1]) if numbers else 0


def _focal_ratio(shared: Dict[str, Any], frame_data: Dict[str, Any]) -> float:
    """Focal length divided by image width; the frame's own values win."""
    width = float(frame_data.get("w", shared.get("w", 1920)))
    for intrinsics in (frame_data, shared):
        if "fl_x" in intrinsics:
            return float(intrinsics["fl_x"]) / width
        if "camera_angle_x" in intrinsics:
            return 0.5 / math.tan(0.5 * float(intrinsics["camera_angle_x"]))
    return 1000 / width


def _closest_rotates(rotates: Sequence[float], previous: Sequence[float]) -> Tuple[float, ...]:
    """The XYZ Euler angles for the same rotation as ``rotates`` nearest to ``previous``."""
    rx, ry, rz = rotates
    if abs(abs(ry) - 90) < 1e-3:
        # Gimbal lock: only rz - rx (rz + rx at -90) is defined, so keep rz.
        rx += math.copysign(1, ry) * (previous[2] - rz)
        rz = previous[2]
    candidates = [
        tuple(a + 360 * round((p - a) / 360) for a, p in zip(angles, previous))
        for angles in ((rx, ry, rz), (rx + 180, 180 - ry, rz + 180))
    ]
    return min(candidates, key=lambda c: sum(abs(a - p) for a, p in zip(c, previous)))


def create_animated_camera(
    json_path: str,
    global_scale: float = 1.0,
    cam_name: str = "Nerfstudio_Animated_Cam",
    aperture_width: float = 36.0,
    subnet_name: str = _DEFAULT_SUBNET_NAME,
) -> Optional[hou.ObjNode]:
    """Build a keyframed Houdini camera from a Nerfstudio ``transforms.json``.

    Args:
        json_path: Path to the Nerfstudio JSON file.
        global_scale: Scalar applied to translation values.
        cam_name: Camera node name (recreated if already present).
        aperture_width: Aperture (mm) used together with the JSON's
            ``fl_x`` / ``w`` (or ``camera_angle_x``) to compute focal length in
            mm. Per-frame values win over the shared ones.
        subnet_name: Name of the ``/obj`` subnet that holds the camera;
            created if it does not exist.

    Returns:
        The created camera node, or ``None`` if the file is missing or
        contains no frames.
    """
    if not os.path.isfile(json_path):
        _notify(f"Error: File not found at:\n{json_path}")
        return None

    print(f"Loading JSON: {json_path}")
    with open(json_path, "r") as f:
        data = json.load(f)

    frames = data.get("frames", [])
    frames.sort(key=_get_frame_num)

    if not frames:
        print("No frames found in JSON.")
        return None

    first = {**data, **frames[0]}
    img_w = float(first.get("w", 1920))
    img_h = float(first.get("h", 1080))
    focals = [_focal_ratio(data, frame_data) * aperture_width for frame_data in frames]
    channels = ["tx", "ty", "tz", "rx", "ry", "rz"]
    if len(set(focals)) > 1:
        channels.append("focal")

    obj = hou.node("/obj")
    subnet = obj.node(subnet_name) or obj.createNode("subnet", subnet_name)

    cam = subnet.node(cam_name)
    if cam:
        cam.destroy()
    cam = subnet.createNode("cam", cam_name)

    print(f"Creating animation for {len(frames)} frames...")

    cam.parm("resx").set(img_w)
    cam.parm("resy").set(img_h)
    cam.parm("aperture").set(aperture_width)
    cam.parm("focal").set(focals[0])
    cam.parm("iconscale").set(0.5)

    # Reserved for future coordinate-system corrections (currently identity).
    correction_rot = hou.hmath.buildRotate(0, 0, 0)

    with hou.undos.group("Import Nerfstudio Camera"):
        rot = (0.0, 0.0, 0.0)
        for frame_data, focal in zip(frames, focals):
            f_num = _get_frame_num(frame_data)
            raw_mtx = frame_data["transform_matrix"]

            if isinstance(raw_mtx[0], list):
                flat_mtx = [v for row in raw_mtx for v in row]
            else:
                flat_mtx = raw_mtx

            # Column-major (Nerfstudio) -> row-major (Houdini)
            h_mtx = hou.Matrix4(tuple(flat_mtx)).transposed()
            final_mtx = h_mtx * correction_rot

            tra = final_mtx.extractTranslates()
            rot = _closest_rotates(final_mtx.extractRotates(), rot)

            values = (
                tra[0] * global_scale,
                tra[1] * global_scale,
                tra[2] * global_scale,
                rot[0],
                rot[1],
                rot[2],
                focal,
            )

            for p_name, val in zip(channels, values):
                k = hou.Keyframe()
                k.setFrame(f_num)
                k.setValue(val)
                k.setExpression("linear()")
                cam.parm(p_name).setKeyframe(k)

    start_frame = _get_frame_num(frames[0])
    end_frame = _get_frame_num(frames[-1])
    hou.playbar.setFrameRange(start_frame, end_frame)
    hou.playbar.setPlaybackRange(start_frame, end_frame)
    hou.setFrame(start_frame)

    subnet.layoutChildren()
    print(f"Success! Animated camera created at: {cam.path()}")
    return cam
