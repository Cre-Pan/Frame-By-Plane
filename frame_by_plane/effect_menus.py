"""Effect menus: Add Effect, effect family variants and the object context menus.

Moved out of geometry_nodes.py unchanged. geometry_nodes re-exports these
names for existing callers and reloads this module with itself.
"""

import json

import bpy
from bpy.props import StringProperty
from bpy.types import Menu, Operator

from .geometry_nodes import (
    FBP_DATA_ERRORS,
    FBP_EFFECT_DUOTONE,
    FBP_EFFECT_FALSE_COLOR,
    FBP_EFFECT_LAYER_BLEND,
    FBP_MT_GenericMeshEffects,
    _fbp_apply_effect_color_ramp,
    _fbp_apply_mixed_effect_order,
    _fbp_capture_effect_color_ramp,
    _fbp_draw_effect_add_columns,
    _fbp_effect_ref,
    _fbp_effect_ref_effect_id,
    _fbp_effect_ref_instance_id,
    _fbp_effect_solo_candidates,
    _fbp_effect_solo_view,
    _fbp_effect_uses_multi_instances,
    _fbp_mixed_effect_tokens,
    _fbp_relative_effect_order,
    _fbp_select_effect_row,
    _fbp_selected_generic_mesh_targets,
    _fbp_selected_rigs,
    _fbp_store_effect_solo_ids,
    configure_layout,
    fbp_active_effect_id,
    fbp_active_effect_instance_id,
    fbp_add_effect,
    fbp_effect_debug_mode,
    fbp_effect_definition,
    fbp_effect_family_definition,
    fbp_effect_family_id,
    fbp_effect_input_source,
    fbp_effect_is_active,
    fbp_effect_render_visible_state,
    fbp_effect_solo_ids,
    fbp_effect_supported_for_rig,
    fbp_effect_visible_state,
    fbp_feature_enabled,
    fbp_layer_blend_label,
    fbp_layer_blend_short,
    fbp_masks_targeting_effect,
    fbp_normalize_effect_id,
    fbp_remove_effect,
    fbp_remove_effect_instance,
    fbp_set_effect_debug_mode,
    fbp_set_effect_input_source,
    fbp_set_effect_mask_target,
    fbp_set_effect_render_visible,
    fbp_set_effect_visible,
    fbp_set_rna_property_silent,
    fbp_sync_effect_items,
)


def _fbp_draw_family_variant_operator(layout, rigs, source_effect_id, target_effect_id, label):
    row = layout.row(align=False)
    supported = all(
        fbp_effect_supported_for_rig(target_rig, target_effect_id)
        for target_rig in rigs
    )
    already_target_everywhere = bool(rigs) and all(
        fbp_effect_is_active(target_rig, target_effect_id)
        for target_rig in rigs
    )
    current = target_effect_id == source_effect_id
    row.enabled = supported and (current or not already_target_everywhere)
    op = row.operator(
        "fbp.set_effect_family_variant",
        text=str(label),
        icon="CHECKMARK" if current else "BLANK1",
        depress=current,
    )
    op.source_effect_id = source_effect_id
    op.target_effect_id = target_effect_id


def _fbp_variant_menu_effect(context, rig):
    """Effect whose variant dropdown opened the menu.

    The settings panel stores it on the dropdown's layout; without it the
    active Modifiers row decides, and only then the legacy active stack item.
    """
    try:
        effect_id = context.fbp_variant_effect
    except AttributeError:
        effect_id = ""
    effect_id = fbp_normalize_effect_id(effect_id or "")
    if effect_id:
        return effect_id
    try:
        from .ui import _fbp_native_active_effect
        native_effect, _instance = _fbp_native_active_effect(rig)
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        native_effect = ""
    return fbp_normalize_effect_id(native_effect or fbp_active_effect_id(rig))


class FBP_MT_DuotoneVariants(Menu):
    bl_idname = "FBP_MT_duotone_variants"
    bl_label = "Duotone"

    def draw(self, context):
        layout = configure_layout(self.layout)
        rigs = _fbp_selected_rigs(context)
        if not rigs:
            layout.label(text="Select a Frame By Plane layer", icon="INFO")
            return
        effect_id = _fbp_variant_menu_effect(context, rigs[0])
        _fbp_draw_family_variant_operator(
            layout, rigs, effect_id, FBP_EFFECT_DUOTONE, "Duotone"
        )
        _fbp_draw_family_variant_operator(
            layout, rigs, effect_id, FBP_EFFECT_FALSE_COLOR, "False Color"
        )


class FBP_MT_EffectFamilyVariants(Menu):
    bl_idname = "FBP_MT_effect_family_variants"
    bl_label = "Effect Variant"

    def draw(self, context):
        layout = configure_layout(self.layout)
        rigs = _fbp_selected_rigs(context)
        if not rigs:
            layout.label(text="Select a Frame By Plane layer", icon="INFO")
            return
        effect_id = _fbp_variant_menu_effect(context, rigs[0])
        family_id = fbp_effect_family_id(effect_id)
        family = fbp_effect_family_definition(family_id)
        variants = tuple(family.get("variants", ()) or ())
        if not variants:
            layout.label(text="This effect has no variants", icon="INFO")
            return
        layout.label(text=str(family.get("label", "Variant") or "Variant"))
        layout.separator(type="LINE")
        for target_effect_id, label in variants:
            _fbp_draw_family_variant_operator(
                layout, rigs, effect_id, target_effect_id, label
            )


def _fbp_family_variant_ramp_key(effect_id):
    return f"fbp_family_variant_ramp::{fbp_normalize_effect_id(effect_id)}"


def _fbp_store_family_variant_ramp(rig, effect_id):
    state = _fbp_capture_effect_color_ramp(rig, effect_id)
    if state is None:
        return False
    try:
        rig[_fbp_family_variant_ramp_key(effect_id)] = json.dumps(
            state, sort_keys=True, separators=(",", ":")
        )
        return True
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return False


def _fbp_restore_family_variant_ramp(rig, effect_id):
    try:
        raw = rig.get(_fbp_family_variant_ramp_key(effect_id), "")
        state = json.loads(raw) if isinstance(raw, str) and raw else None
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError, json.JSONDecodeError):
        state = None
    return bool(state and _fbp_apply_effect_color_ramp(rig, effect_id, state))


def _fbp_copy_shared_family_properties(rig, source_effect_id, target_effect_id):
    """Copy shared and family-specific settings while switching variants."""
    source = fbp_effect_definition(source_effect_id)
    target = fbp_effect_definition(target_effect_id)
    source_by_socket = {
        str(socket): str(prop)
        for prop, socket in dict(source.get("property_map", {})).items()
    }
    target_by_socket = {
        str(socket): str(prop)
        for prop, socket in dict(target.get("property_map", {})).items()
    }

    def get_value(prop_name, default=None):
        try:
            return getattr(rig, prop_name) if hasattr(rig, prop_name) else default
        except FBP_DATA_ERRORS:
            return default

    def set_value(prop_name, value):
        if value is None or not hasattr(rig, prop_name):
            return False
        return fbp_set_rna_property_silent(rig, prop_name, value)

    copied = False
    for socket_name in sorted(set(source_by_socket) & set(target_by_socket)):
        source_prop = source_by_socket[socket_name]
        target_prop = target_by_socket[socket_name]
        copied = set_value(target_prop, get_value(source_prop)) or copied

    family_id = fbp_effect_family_id(source_effect_id)
    if family_id == "TINT":
        black = (0.0, 0.0, 0.0, 1.0)
        white = (1.0, 1.0, 1.0, 1.0)
        source_effect_id = fbp_normalize_effect_id(source_effect_id)
        target_effect_id = fbp_normalize_effect_id(target_effect_id)
        if source_effect_id == "SOLID_MASK":
            accent = tuple(get_value("fbp_solid_mask_color", white))
            shadows, midtones, highlights = black, accent, accent
            factor = get_value("fbp_solid_mask_factor", 1.0)
        elif source_effect_id == "DUOTONE":
            shadows = tuple(get_value("fbp_duotone_shadows", black))
            highlights = tuple(get_value("fbp_duotone_highlights", white))
            midtones = tuple((float(a) + float(b)) * 0.5 for a, b in zip(shadows, highlights, strict=False))
            factor = 1.0
        elif source_effect_id == "TRITONE":
            shadows = tuple(get_value("fbp_tritone_shadows", black))
            midtones = tuple(get_value("fbp_tritone_midtones", (0.5, 0.5, 0.5, 1.0)))
            highlights = tuple(get_value("fbp_tritone_highlights", white))
            factor = get_value("fbp_tritone_factor", 1.0)
        elif source_effect_id == "FALSE_COLOR":
            shadows = tuple(get_value("fbp_false_color_dark", black))
            highlights = tuple(get_value("fbp_false_color_light", white))
            midtones = tuple((float(a) + float(b)) * 0.5 for a, b in zip(shadows, highlights, strict=False))
            factor = get_value("fbp_false_color_factor", 1.0)
        else:
            shadows, midtones, highlights, factor = black, (0.5, 0.5, 0.5, 1.0), white, 1.0

        if target_effect_id == "SOLID_MASK":
            copied = set_value("fbp_solid_mask_color", highlights) or copied
            copied = set_value("fbp_solid_mask_factor", factor) or copied
        elif target_effect_id == "DUOTONE":
            copied = set_value("fbp_duotone_shadows", shadows) or copied
            copied = set_value("fbp_duotone_highlights", highlights) or copied
        elif target_effect_id == "TRITONE":
            copied = set_value("fbp_tritone_shadows", shadows) or copied
            copied = set_value("fbp_tritone_midtones", midtones) or copied
            copied = set_value("fbp_tritone_highlights", highlights) or copied
            copied = set_value("fbp_tritone_factor", factor) or copied
        elif target_effect_id == "FALSE_COLOR":
            copied = set_value("fbp_false_color_dark", shadows) or copied
            copied = set_value("fbp_false_color_light", highlights) or copied
            copied = set_value("fbp_false_color_factor", factor) or copied
        elif target_effect_id == "RECOLOR":
            copied = set_value("fbp_recolor_factor", factor) or copied

    elif family_id == "BLUR":
        radius_props = {
            "GAUSSIAN_BLUR": ("fbp_gaussian_blur_radius_x", "fbp_gaussian_blur_radius_y"),
            "DIRECTIONAL_BLUR": ("fbp_directional_blur_distance",),
            "DEPTH_BLUR": ("fbp_depth_blur_manual_radius",),
            "TRIANGLE_BLUR": ("fbp_triangle_blur_radius",),
            "TILT_SHIFT": ("fbp_tilt_shift_radius",),
        }
        sample_props = {
            "GAUSSIAN_BLUR": "fbp_gaussian_blur_samples",
            "DIRECTIONAL_BLUR": "fbp_directional_blur_samples",
            "TRIANGLE_BLUR": "fbp_triangle_blur_samples",
        }
        source_radius_values = [
            float(get_value(prop_name, 0.0) or 0.0)
            for prop_name in radius_props.get(fbp_normalize_effect_id(source_effect_id), ())
        ]
        radius = max(source_radius_values, default=0.0)
        for prop_name in radius_props.get(fbp_normalize_effect_id(target_effect_id), ()):
            copied = set_value(prop_name, radius) or copied
        source_samples = sample_props.get(fbp_normalize_effect_id(source_effect_id), "")
        target_samples = sample_props.get(fbp_normalize_effect_id(target_effect_id), "")
        if source_samples and target_samples:
            copied = set_value(target_samples, get_value(source_samples)) or copied

    elif family_id == "PIXELATE":
        grid_props = {
            "PIXELATE": ("fbp_pixelate_resolution", "fbp_pixelate_height"),
            "MOSAIC_JITTER": ("fbp_mosaic_jitter_cells_x", "fbp_mosaic_jitter_cells_y"),
            "HEX_PIXELATE": ("fbp_hex_pixelate_cells_x", "fbp_hex_pixelate_cells_y"),
        }
        source_grid = grid_props.get(fbp_normalize_effect_id(source_effect_id), ())
        target_grid = grid_props.get(fbp_normalize_effect_id(target_effect_id), ())
        if source_grid and target_grid:
            copied = set_value(target_grid[0], get_value(source_grid[0])) or copied
            copied = set_value(target_grid[1], get_value(source_grid[1])) or copied

    return copied


def fbp_switch_effect_family_variant(rig, source_effect_id, target_effect_id):
    source_effect_id = fbp_normalize_effect_id(source_effect_id)
    target_effect_id = fbp_normalize_effect_id(target_effect_id)
    if not rig or not source_effect_id or not target_effect_id:
        return False
    if source_effect_id == target_effect_id:
        return True
    if fbp_effect_family_id(source_effect_id) != fbp_effect_family_id(target_effect_id):
        return False
    if not fbp_effect_is_active(rig, source_effect_id):
        return False
    if fbp_effect_is_active(rig, target_effect_id):
        return False

    # A duplicated (MULTI) effect switches only the selected instance; its
    # other instances keep their own settings.
    source_instances = [
        _fbp_effect_ref_instance_id(token)
        for token in _fbp_mixed_effect_tokens(rig)
        if _fbp_effect_ref_effect_id(token) == source_effect_id
    ]
    source_instance = ""
    if _fbp_effect_uses_multi_instances(source_effect_id) and source_instances:
        active_instance = (
            fbp_active_effect_instance_id(rig)
            if fbp_active_effect_id(rig) == source_effect_id else ""
        )
        source_instance = (
            active_instance if active_instance in source_instances
            else source_instances[0]
        )
    partial = len(source_instances) > 1
    source_ref = _fbp_effect_ref(source_effect_id, source_instance)

    visible = fbp_effect_visible_state(rig, source_effect_id, source_instance)
    render_visible = fbp_effect_render_visible_state(
        rig, source_effect_id, source_instance
    )
    solo_view = _fbp_effect_solo_view(source_effect_id)
    solo_before = tuple(fbp_effect_solo_ids(rig, solo_view))
    source_was_soloed = source_effect_id in solo_before
    source_input = fbp_effect_input_source(rig, source_effect_id, source_instance)
    source_debug = fbp_effect_debug_mode(rig, source_effect_id)
    attached_masks = tuple(
        fbp_masks_targeting_effect(rig, source_effect_id, source_instance)
    )
    _fbp_store_family_variant_ramp(rig, source_effect_id)

    _fbp_select_effect_row(rig, source_effect_id, instance_id=source_instance)
    if not fbp_add_effect(
        rig, target_effect_id, sync_items=False, inherit_active_group=True
    ):
        return False
    # The variant takes over the source row's place in the stack.
    order = _fbp_mixed_effect_tokens(rig)
    target_ref = next(
        (token for token in order if _fbp_effect_ref_effect_id(token) == target_effect_id),
        "",
    )
    desired = _fbp_relative_effect_order(rig, (target_ref,), source_ref, "BEFORE")
    if desired and tuple(desired) != tuple(order):
        _fbp_apply_mixed_effect_order(rig, desired)
    _fbp_copy_shared_family_properties(rig, source_effect_id, target_effect_id)
    _fbp_restore_family_variant_ramp(rig, target_effect_id)
    fbp_set_effect_visible(rig, target_effect_id, visible)
    fbp_set_effect_render_visible(rig, target_effect_id, render_visible)
    if fbp_effect_definition(target_effect_id).get("supports_input_source"):
        fbp_set_effect_input_source(rig, target_effect_id, source_input)
    if tuple(fbp_effect_definition(target_effect_id).get("debug_modes", ()) or ()):
        fbp_set_effect_debug_mode(rig, target_effect_id, source_debug)
    for mask_effect_id in attached_masks:
        # Duplicable variants are addressed by their concrete instance.
        fbp_set_effect_mask_target(rig, mask_effect_id, target_ref or target_effect_id)

    removed = (
        fbp_remove_effect_instance(
            rig, source_effect_id, source_instance, sync_items=False
        )
        if partial
        else fbp_remove_effect(rig, source_effect_id, sync_items=False)
    )
    if not removed:
        fbp_remove_effect(rig, target_effect_id, sync_items=False)
        return False
    if source_was_soloed:
        desired_solo = {
            effect_id for effect_id in solo_before
            if (partial or effect_id != source_effect_id)
            and fbp_effect_is_active(rig, effect_id)
        }
        desired_solo.add(target_effect_id)
        for effect_id in _fbp_effect_solo_candidates(rig, solo_view):
            fbp_set_effect_visible(rig, effect_id, effect_id in desired_solo)
        _fbp_store_effect_solo_ids(rig, solo_view, desired_solo)
    fbp_sync_effect_items(rig)
    _fbp_select_effect_row(rig, target_effect_id)
    try:
        from .effect_controls import sync_active_effect_controls
        # Variant replacement is one UNDO operator: create any missing helper
        # synchronously so it belongs to the same transaction.
        sync_active_effect_controls(
            getattr(bpy, "context", None), create_missing=True
        )
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    return True


class FBP_OT_SetEffectFamilyVariant(Operator):
    bl_idname = "fbp.set_effect_family_variant"
    bl_label = "Set Effect Variant"
    bl_description = "Replace the selected effect with another variant from the same family while preserving order, masks and shared settings"
    bl_options = {"REGISTER", "UNDO"}

    source_effect_id: StringProperty(description='Effect to replace', default="", options={"SKIP_SAVE"})
    target_effect_id: StringProperty(description='Variant to use', default="", options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return bool(_fbp_selected_rigs(context))

    def execute(self, context):
        rigs = _fbp_selected_rigs(context)
        family = fbp_effect_family_definition(self.source_effect_id)
        variants = tuple(family.get("variants", ()) or ())
        changed = 0
        for rig in rigs:
            if fbp_effect_is_active(rig, self.target_effect_id):
                continue
            # Replace the clicked row; other selected layers fall back to the
            # first active variant of the same family.
            source_effect_id = fbp_normalize_effect_id(self.source_effect_id)
            current_effect_id = source_effect_id if fbp_effect_is_active(
                rig, source_effect_id
            ) else next((
                effect_id for effect_id, _label in variants
                if fbp_effect_is_active(rig, effect_id)
            ), "")
            if current_effect_id and fbp_switch_effect_family_variant(
                rig, current_effect_id, self.target_effect_id
            ):
                changed += 1
        if not changed:
            self.report({"INFO"}, "The selected variant is already active")
            return {"CANCELLED"}
        fbp_sync_effect_items(rigs[0], rigs)
        return {"FINISHED"}


class FBP_OT_AddEffectFamily(Operator):
    bl_idname = "fbp.add_effect_family"
    bl_label = "Add Effect Family"
    bl_description = "Add the default variant of a unified Frame By Plane effect family"
    bl_options = {"REGISTER", "UNDO"}

    family_id: StringProperty(description='Family Id value used by the current effect-stack action. Changes are applied only to compatible Frame By Plane data.', default="", options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return bool(_fbp_selected_rigs(context))

    def execute(self, context):
        family = fbp_effect_family_definition(self.family_id)
        default_effect_id = str(family.get("default", "") or "")
        variants = tuple(family.get("variants", ()) or ())
        rigs = _fbp_selected_rigs(context)
        if not default_effect_id or not rigs:
            return {"CANCELLED"}
        common_variants = [
            effect_id for effect_id, _label in variants
            if all(fbp_effect_supported_for_rig(rig, effect_id) for rig in rigs)
        ]
        if not common_variants:
            self.report({"WARNING"}, "No variant in this family supports every selected layer")
            return {"CANCELLED"}
        target_effect_id = (
            default_effect_id if default_effect_id in common_variants
            else common_variants[0]
        )
        changed = 0
        already = 0
        failed = 0
        for rig in rigs:
            active_variant = next(
                (effect_id for effect_id, _label in variants if fbp_effect_is_active(rig, effect_id)),
                "",
            )
            if active_variant:
                already += 1
                continue
            if fbp_add_effect(rig, target_effect_id, sync_items=False):
                changed += 1
            else:
                failed += 1
        fbp_sync_effect_items(rigs[0], rigs)
        if not changed:
            if failed:
                self.report({"WARNING"}, f"Could not add {family.get('label', target_effect_id)} to the selected layer")
            else:
                self.report({"INFO"}, "This effect family is already present")
            return {"CANCELLED"}
        _fbp_select_effect_row(rigs[0], target_effect_id, rigs)
        label = str(family.get("label", target_effect_id) or target_effect_id)
        layer_word = "layer" if changed == 1 else "layers"
        message = f"Added {label} to {changed} {layer_word}"
        if already:
            message += f"; already present on {already}"
        if failed:
            message += f"; failed on {failed}"
        self.report({"WARNING"} if failed else {"INFO"}, message)
        return {"FINISHED"}


class FBP_MT_AddEffect(Menu):
    bl_idname = "FBP_MT_add_effect"
    bl_label = "Add Effect"
    bl_options = {"SEARCH_ON_KEY_PRESS"}

    def draw(self, context):
        layout = configure_layout(self.layout)
        if not _fbp_selected_rigs(context):
            layout.label(text="Select a Frame By Plane layer", icon="INFO")
            return
        layout.menu(
            "FBP_MT_object_effects_2d",
            text="Image Effects",
            icon="SHADERFX",
        )
        layout.menu(
            "FBP_MT_object_masks",
            text="Mask",
            icon="MOD_MASK",
        )


class FBP_MT_ObjectEffects2D(Menu):
    bl_idname = "FBP_MT_object_effects_2d"
    bl_label = "Image Effects"
    bl_options = {"SEARCH_ON_KEY_PRESS"}

    def draw(self, context):
        if not _fbp_selected_rigs(context):
            self.layout.label(text="Select a Frame By Plane layer", icon="INFO")
            return
        _fbp_draw_effect_add_columns(self.layout, context, "2D")


class FBP_MT_ObjectEffects3D(Menu):
    bl_idname = "FBP_MT_object_effects_3d"
    bl_label = "Mesh Effects"
    bl_options = {"SEARCH_ON_KEY_PRESS"}

    def draw(self, context):
        if not _fbp_selected_rigs(context):
            self.layout.label(text="Select a Frame By Plane layer", icon="INFO")
            return
        _fbp_draw_effect_add_columns(self.layout, context, "3D")


class FBP_MT_ObjectMasks(Menu):
    bl_idname = "FBP_MT_object_masks"
    bl_label = "Mask"
    bl_options = {"SEARCH_ON_KEY_PRESS"}

    def draw(self, context):
        if not _fbp_selected_rigs(context):
            self.layout.label(text="Select a Frame By Plane layer", icon="INFO")
            return
        _fbp_draw_effect_add_columns(self.layout, context, "MASK")


class FBP_MT_ObjectImageEffects(Menu):
    """Image-domain entry point containing both shader effects and masks."""

    bl_idname = "FBP_MT_object_image_effects"
    bl_label = "Image"
    bl_options = {"SEARCH_ON_KEY_PRESS"}

    def draw(self, context):
        layout = configure_layout(self.layout)
        if not _fbp_selected_rigs(context):
            layout.label(text="Select a Frame By Plane layer", icon="INFO")
            return
        layout.menu(
            FBP_MT_ObjectEffects2D.bl_idname,
            text="Image Effects",
            icon="SHADERFX",
        )
        layout.menu(
            FBP_MT_ObjectMasks.bl_idname,
            text="Mask",
            icon="MOD_MASK",
        )


class FBP_MT_PieEffectDomains(Menu):
    """Compact Z Pie overflow containing only non-mask effect domains."""

    bl_idname = "FBP_MT_pie_effect_domains"
    bl_label = "Effects"

    def draw(self, context):
        layout = configure_layout(self.layout)
        if not _fbp_selected_rigs(context):
            layout.label(text="Select a Frame By Plane layer", icon="INFO")
            return
        layout.menu(
            FBP_MT_ObjectEffects2D.bl_idname,
            text="Image Effects",
            icon="SHADERFX",
        )
        layout.menu(
            FBP_MT_ObjectEffects3D.bl_idname,
            text="Mesh Effects",
            icon="MOD_SCATTER_ON_SURFACE",
        )


class FBP_MT_ObjectEffects(Menu):
    bl_idname = "FBP_MT_object_effects"
    bl_label = "Frame By Plane Effects"
    bl_options = {"SEARCH_ON_KEY_PRESS"}

    def draw(self, context):
        layout = configure_layout(self.layout)
        if not _fbp_selected_rigs(context):
            layout.label(text="Select a Frame By Plane layer", icon="INFO")
            return
        layout.menu(
            FBP_MT_ObjectEffects2D.bl_idname,
            text="Image Effects",
            icon="SHADERFX",
        )
        layout.menu(
            FBP_MT_ObjectMasks.bl_idname,
            text="Mask",
            icon="MOD_MASK",
        )


def _fbp_context_layer_blend_mode(rig):
    """Read the lightweight persistent Blend state for context-menu labels."""
    if rig is None:
        return "NORMAL"
    definition = fbp_effect_definition(FBP_EFFECT_LAYER_BLEND)
    enabled_key = str(
        definition.get("enabled_key", "fbp_effect_layer_blend")
        or "fbp_effect_layer_blend"
    )
    try:
        if not bool(rig.get(enabled_key, False)):
            return "NORMAL"
        return str(getattr(rig, "fbp_layer_blend_mode", "MULTIPLY") or "MULTIPLY").upper()
    except FBP_DATA_ERRORS:
        return "NORMAL"


def _fbp_context_layer_blend_text(rigs):
    modes = {_fbp_context_layer_blend_mode(rig) for rig in rigs if rig is not None}
    if len(modes) != 1:
        return "Blend · Mixed"
    mode = next(iter(modes))
    return f"Blend · {fbp_layer_blend_short(mode)}  {fbp_layer_blend_label(mode)}"


def _fbp_draw_object_context_effects(self, context):
    """Prepend Blend, contextual masks and Effects to Blender's menu."""
    rigs = _fbp_selected_rigs(context)
    generic_meshes = (
        _fbp_selected_generic_mesh_targets(context)
        if fbp_feature_enabled(getattr(context, "scene", None), "generic_mesh_effects")
        else []
    )
    if not rigs and not generic_meshes:
        return

    active = getattr(context, "active_object", None)
    try:
        from .object_masks import (
            find_object_mask_controller_owner,
            is_object_mask_controller,
            object_mask_controller_shape,
            object_mask_label,
            object_mask_lock_property,
            object_mask_show_property,
        )
        if active is not None and is_object_mask_controller(active):
            shape = object_mask_controller_shape(active) or "SQUARE"
            owner = find_object_mask_controller_owner(active)
            if owner is not None:
                label = object_mask_label(shape)
                self.layout.label(text=f"{label} Shape Mask", icon="MOD_MASK")
                row = self.layout.row(align=True)
                edit = row.operator(
                    "fbp.edit_object_mask_helper",
                    text="Edit Shape",
                    icon="EDITMODE_HLT",
                )
                edit.rig_name = owner.name
                edit.shape = shape
                recreate = row.operator(
                    "fbp.recreate_object_mask_helper",
                    text="",
                    icon="FILE_REFRESH",
                )
                recreate.rig_name = owner.name
                recreate.shape = shape

                show_prop = object_mask_show_property(shape)
                lock_prop = object_mask_lock_property(shape)
                controls = self.layout.row(align=True)
                if hasattr(owner, show_prop):
                    visible = bool(getattr(owner, show_prop, True))
                    controls.prop(
                        owner, show_prop, text="Show Helper", toggle=True,
                        icon="HIDE_OFF" if visible else "HIDE_ON",
                    )
                if hasattr(owner, lock_prop):
                    locked = bool(getattr(owner, lock_prop, True))
                    controls.prop(
                        owner, lock_prop, text="Lock 3D", toggle=True,
                        icon="LOCKED" if locked else "UNLOCKED",
                    )
                self.layout.separator()
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass

    # Blender submenus open on hover, so Blend no longer requires an extra
    # click. It intentionally sits immediately above Effects.
    if rigs:
        self.layout.menu(
            "FBP_MT_layer_blend_dropdown",
            text=_fbp_context_layer_blend_text(rigs),
            icon="NODE_MATERIAL",
        )
        self.layout.menu(
            FBP_MT_ObjectEffects.bl_idname,
            text="Effects",
            icon="SHADERFX",
        )
    elif generic_meshes:
        self.layout.menu(
            FBP_MT_GenericMeshEffects.bl_idname,
            text="Frame By Plane Mesh Effects",
            icon="MOD_SCATTER_ON_SURFACE",
        )
    self.layout.separator()
