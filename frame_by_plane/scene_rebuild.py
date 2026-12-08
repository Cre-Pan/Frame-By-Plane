"""Project Doctor: Rebuild Scene.

Regenerates everything Frame By Plane builds for each layer (rig wire, plane
mesh with Crop / Extend, materials, image playback, effect modifiers, masks,
viewport controls and layer relations) in place. Objects, positions, keyframes,
constraints, parenting and layer settings are kept. A copy of the .blend is
saved first, and the whole rebuild is one Undo step.
"""

import os
import tempfile
import time
from pathlib import Path

import bpy
from bpy.types import Operator

from .runtime import FBP_DATA_ERRORS, fbp_warn

_STEP_ERRORS = (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError, KeyError, OSError)

REPORT_NAME = "FBP_Rebuild_Scene"

# Parts of the persistence contract the user owns. A rebuild must leave them
# exactly as they were; generated meshes, nodes and materials may change.
_USER_RIG_KEYS = ("name", "backend", "transform", "animation", "constraints", "properties", "frames", "relations")
_USER_PLANE_KEYS = ("name", "parent", "transform", "animation", "constraints")


def _backup_path():
    stamp = time.strftime("%Y%m%d-%H%M%S")
    if bpy.data.filepath:
        source = Path(bpy.data.filepath)
        return str(source.with_name(f"{source.stem}_before_rebuild_{stamp}.blend"))
    return os.path.join(tempfile.gettempdir(), f"untitled_before_rebuild_{stamp}.blend")


def fbp_save_rebuild_backup():
    """Save a copy of the current file; returns its path or raises."""
    path = _backup_path()
    result = bpy.ops.wm.save_as_mainfile(filepath=path, copy=True, check_existing=False)
    if 'FINISHED' not in result or not os.path.isfile(path):
        raise RuntimeError("the backup copy could not be saved")
    return path


def _user_contract(scene):
    from .persistence import _fbp_build_persistence_contract

    contract, _assigned, _duplicates = _fbp_build_persistence_contract(scene)
    rigs = {}
    for item in contract.get("rigs", ()):
        plane = dict(item.get("plane", {}) or {})
        key = str(item.get("id", "") or item.get("name", ""))
        rigs[key] = {
            **{name: item.get(name) for name in _USER_RIG_KEYS},
            "plane": {name: plane.get(name) for name in _USER_PLANE_KEYS},
        }
    return rigs


def _changed_layers(before, after):
    changed = []
    for key in sorted(set(before) | set(after)):
        old, new = before.get(key), after.get(key)
        if old == new:
            continue
        name = str((old or new or {}).get("name", key))
        if old is None or new is None:
            changed.append(f"{name}: layer {'added' if old is None else 'missing'}")
            continue
        parts = [part for part in _USER_RIG_KEYS + ("plane",) if old.get(part) != new.get(part)]
        changed.append(f"{name}: {', '.join(parts)}")
    return changed


def _run(label, failures, function, *args, **kwargs):
    try:
        return function(*args, **kwargs)
    except _STEP_ERRORS as exc:
        failures.append(f"{label}: {exc}")
        fbp_warn(f"Rebuild Scene: {label} failed", exc)
        return None


def _rebuild_backend(rig):
    from .core import fbp_layer_backend_type, fbp_refresh_sequence_backend_from_rig

    backend = str(fbp_layer_backend_type(rig) or "")
    if backend in {'NATIVE_IMAGE', 'NATIVE_SEQUENCE', 'NATIVE_MOVIE'}:
        from .native_backend import (
            _native_material_from_rig,
            fbp_native_adopt_saved_extension_mode,
            fbp_native_rig_contract_issues,
            rebuild_native_sequence_from_rig,
        )
        from .operator_sequence import _fbp_refresh_media_rig

        fbp_native_adopt_saved_extension_mode(rig, _native_material_from_rig(rig))
        stats = _fbp_refresh_media_rig(rig) or {}
        if fbp_native_rig_contract_issues(rig):
            if not rebuild_native_sequence_from_rig(rig):
                raise RuntimeError("image playback could not be rebuilt")
        remaining = fbp_native_rig_contract_issues(rig)
        if remaining:
            raise RuntimeError("; ".join(remaining[:2]))
        return bool(stats.get("ok", True))
    if backend == 'CUTOUT':
        from .operator_sequence import _fbp_refresh_media_rig

        stats = _fbp_refresh_media_rig(rig) or {}
        return bool(stats.get("ok", False))
    return bool(fbp_refresh_sequence_backend_from_rig(rig))


def fbp_rebuild_scene(context, scene=None):
    """Regenerate every Frame By Plane layer of ``scene`` in place.

    Returns a dict with ``layers``, ``rebuilt``, ``failures`` (list of text)
    and ``changed`` (user data that differs afterwards; should be empty).
    """
    scene = scene or context.scene
    from .layers import iter_scene_fbp_rigs

    rigs = [rig for rig in iter_scene_fbp_rigs(scene, fallback=True) if getattr(rig, "is_fbp_control", False)]
    failures = []
    before = _run("read layer settings", failures, _user_contract, scene) or {}

    from .builder import fbp_apply_rig_shape
    from .core import fbp_refresh_crop_extend
    from .materials import ensure_fbp_plane_material_integrity

    rebuilt = 0
    for rig in rigs:
        name = str(getattr(rig, "name", "layer"))
        layer_failures = len(failures)
        _run(f"{name} · media", failures, _rebuild_backend, rig)
        _run(f"{name} · material", failures, ensure_fbp_plane_material_integrity, rig)
        _run(f"{name} · crop / extend", failures, fbp_refresh_crop_extend, rig, context)
        if str(getattr(rig, "fbp_rig_shape", "DEFAULT") or "DEFAULT").upper() != "CUSTOM":
            _run(f"{name} · rig", failures, fbp_apply_rig_shape, rig)
        try:
            from .geometry_nodes import audit_mask_stack_rig
        except ImportError:
            audit_mask_stack_rig = None
        if audit_mask_stack_rig is not None:
            _run(f"{name} · mask stack", failures, audit_mask_stack_rig, rig, repair=True)
        rebuilt += int(len(failures) == layer_failures)

    from .geometry_nodes import fbp_resync_geometry_effects

    _run("effects", failures, fbp_resync_geometry_effects)
    try:
        from .object_masks import audit_object_masks

        _run("shape masks", failures, audit_object_masks, tuple(rigs), repair=True, context=context)
    except ImportError:
        pass
    try:
        from .effect_controls import audit_effect_controls

        _run("viewport controls", failures, audit_effect_controls, scene, repair=True, context=context)
    except ImportError:
        pass
    try:
        from .drawing_plane import fbp_refresh_drawing_scene

        _run("cutout planes", failures, fbp_refresh_drawing_scene, scene)
    except ImportError:
        pass
    try:
        from .materials import fbp_refresh_material_render_methods

        _run("render methods", failures, fbp_refresh_material_render_methods, scene)
    except ImportError:
        pass
    try:
        from .effect_masks import fbp_schedule_clipping_mask_sync

        _run("layer relations", failures, fbp_schedule_clipping_mask_sync, scene, collections=None)
    except ImportError:
        pass

    after = _run("compare layer settings", failures, _user_contract, scene) or {}
    changed = _changed_layers(before, after) if before and after else []
    return {"layers": len(rigs), "rebuilt": rebuilt, "failures": failures, "changed": changed}


class FBP_OT_RebuildScene(Operator):
    bl_idname = "fbp.rebuild_scene"
    bl_label = "Rebuild Scene"
    bl_description = (
        "Regenerate every layer's rig, plane mesh, materials, image playback, effects and masks "
        "in place. Positions, keyframes and settings are kept; a copy of the file is saved first"
    )
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        scene = getattr(context, "scene", None)
        if scene is None:
            return False
        if str(getattr(context, "mode", "OBJECT") or "OBJECT") != "OBJECT":
            cls.poll_message_set("Switch to Object Mode to rebuild the scene")
            return False
        from .layers import iter_scene_fbp_rigs

        if next(iter(iter_scene_fbp_rigs(scene, fallback=True)), None) is None:
            cls.poll_message_set("The scene has no Frame By Plane layers")
            return False
        return True

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(
            self, event,
            title="Rebuild Scene",
            message="Regenerate every layer in place. A copy of the file is saved first; Ctrl+Z undoes it.",
            confirm_text="Rebuild",
        )

    def execute(self, context):
        try:
            from .core import fbp_is_rendering_now

            if fbp_is_rendering_now():
                self.report({'WARNING'}, "Wait for the render to finish")
                return {'CANCELLED'}
        except ImportError:
            pass
        try:
            backup = fbp_save_rebuild_backup()
        except (*FBP_DATA_ERRORS, RuntimeError, OSError) as exc:
            self.report({'ERROR'}, f"Rebuild Scene cancelled: {exc}")
            return {'CANCELLED'}

        result = fbp_rebuild_scene(context, context.scene)

        from .diagnostics import write_diagnostic_report

        lines = [
            "Frame By Plane — Rebuild Scene",
            "==============================",
            f"Scene: {getattr(context.scene, 'name', '')}",
            f"Backup: {backup}",
            f"Layers rebuilt: {result['rebuilt']}/{result['layers']}",
            "",
            "Problems",
            "--------",
        ]
        lines.extend(f"- {item}" for item in result["failures"]) if result["failures"] else lines.append("- None")
        lines.extend(("", "Layer data that changed (should be none)", "----------------------------------------"))
        lines.extend(f"- {item}" for item in result["changed"]) if result["changed"] else lines.append("- None")
        bad = bool(result["failures"] or result["changed"])
        summary = f"Rebuild Scene · {result['rebuilt']}/{result['layers']} layers"
        write_diagnostic_report(
            context.scene, REPORT_NAME, lines, summary=summary,
            status="WARNING" if bad else "PASS",
        )
        try:
            bpy.ops.fbp.project_health_check(repair=False)
        except (RuntimeError, AttributeError):
            pass
        backup_name = os.path.basename(backup)
        if result["changed"]:
            self.report(
                {'ERROR'},
                f"{summary} · layer data changed on {len(result['changed'])} layer(s): Ctrl+Z, or open {backup_name}",
            )
        elif result["failures"]:
            self.report({'WARNING'}, f"{summary} · {len(result['failures'])} problem(s), see {REPORT_NAME} · backup {backup_name}")
        else:
            self.report({'INFO'}, f"{summary} · backup {backup_name}")
        return {'FINISHED'}
