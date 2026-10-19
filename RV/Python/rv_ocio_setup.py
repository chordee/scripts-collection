"""OpenColorIO source and display setup for RV.

Automatically configures OCIO nodes in RV pipelines:
- RVDisplayPipelineGroup -> OCIODisplay (with preferred view resolution)
- RVLinearizePipelineGroup -> OCIOFile (with fallback to ACEScg / scene_linear)
- RVLookPipelineGroup -> OCIOLook
"""

import os
import sys
from rv import commands
import PyOpenColorIO as OCIO

PREFERRED_VIEWS = [
    "ACES 2.0 - SDR 100 nits (Rec.709)",
    "ACES 1.0 - SDR Video",
]

DEFAULT_FILE_COLORSPACE = "ACEScg"


def _resolve_default_view(config, display):
    default_view = config.getDefaultView(display)
    available_views = list(config.getViews(display))
    if default_view in PREFERRED_VIEWS:
        return default_view
    for view in PREFERRED_VIEWS:
        if view in available_views:
            return view
    return default_view


def _resolve_file_colorspace(config, media, attributes):
    inspace = config.parseColorSpaceFromString(media) if media else ""
    if not inspace:
        inspace = attributes.get("default_setting", "")
    if not inspace:
        cs_names = [cs.getName() for cs in config.getColorSpaces()]
        if DEFAULT_FILE_COLORSPACE in cs_names:
            inspace = DEFAULT_FILE_COLORSPACE
        else:
            inspace = OCIO.ROLE_SCENE_LINEAR
    return inspace


def ocio_config_from_media(media, attributes):
    if os.getenv("OCIO") is not None:
        return OCIO.GetCurrentConfig()

    config_path = commands.readSettings("ocio_source_setup", "ocio_config", "")
    if config_path and os.path.isfile(config_path):
        cfg = OCIO.Config.CreateFromFile(config_path)
        OCIO.SetCurrentConfig(cfg)
        return cfg

    raise Exception("OCIO environment variable and ocio_config setting are both unset")


def ocio_node_from_media(config, node, default, media=None, attributes=None):
    if attributes is None:
        attributes = {}
    result = [{"nodeType": d, "context": {}, "properties": {}} for d in default]
    nodeType = commands.nodeType(node)

    if nodeType == "RVDisplayPipelineGroup":
        display = config.getDefaultDisplay()
        view = _resolve_default_view(config, display)
        result = [
            {
                "nodeType": "OCIODisplay",
                "context": {},
                "properties": {
                    "ocio.function": "display",
                    "ocio.inColorSpace": OCIO.ROLE_SCENE_LINEAR,
                    "ocio_display.view": view,
                    "ocio_display.display": display,
                },
            }
        ]

    elif nodeType == "RVLinearizePipelineGroup":
        inspace = _resolve_file_colorspace(config, media, attributes)
        if inspace != "":
            result = [
                {
                    "nodeType": "OCIOFile",
                    "context": {},
                    "properties": {
                        "ocio.function": "color",
                        "ocio.inColorSpace": inspace,
                        "ocio_color.outColorSpace": OCIO.ROLE_SCENE_LINEAR,
                    },
                },
                {"nodeType": "RVLensWarp", "context": {}, "properties": {}},
            ]

    elif nodeType == "RVLookPipelineGroup":
        look = attributes.get("default_setting", "")
        if look != "":
            result = [
                {
                    "nodeType": "OCIOLook",
                    "context": {},
                    "properties": {"ocio.function": "look", "ocio_look.look": look},
                }
            ]

    return result


mod = sys.modules.get("ocio_source_setup")
if mod is not None and hasattr(mod, "OCIO_DEFAULTS"):
    mod.OCIO_DEFAULTS["OCIOFile"] = DEFAULT_FILE_COLORSPACE
