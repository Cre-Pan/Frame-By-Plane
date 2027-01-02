"""Clipping masks for the native Grease Pencil layer list.

Blender draws the Grease Pencil layer list (Object Data > Layers, and the
Layers popover in the top bar) with a C++ tree view that Python cannot add
columns to. Better Grease Pencil therefore adds its Clipping Mask toggle to the
side column of that same list, next to the native add/remove/move buttons,
and it acts on the active layer or group.

Turning clipping on for a node (layer or group) links it to the node directly
below it in the same group, with Blender's own layer masks:

* the node below is a layer: that layer becomes the mask;
* the node below is a group: every layer inside it becomes a mask;
* the clipped node is a group: every layer inside it gets the mask.

Example: Clean, Rough and Fill from top to bottom. Clean clipped on Rough,
Rough clipped on Fill, and Fill cannot clip because nothing is below it.

The masks are ordinary native masks (``layer.mask_layers`` + ``use_masks``),
visible and editable in the native Masks sub-panel. Better Grease Pencil remembers
which nodes the artist clipped and which masks it added itself, so moving a
layer re-links it to its new neighbour and turning clipping off removes only
the masks it created.
"""

from __future__ import annotations

import bpy
from bpy.props import BoolProperty, StringProperty
from bpy.types import Operator
from ._shared.registration import (
    append_handler_once,
    register_classes,
    remove_handlers_by_name,
    unregister_classes,
)

from ._shared.icons import icon_kwargs
from . import layer_names
from .layer_names import is_group as _is_group, iter_nodes as _iter_nodes, node_key


def clipping_mask_icon_kwargs(active=False):
    """Icon for the Clipping Mask toggle, with Blender's own as fallback."""
    if active:
        return icon_kwargs("clipping_mask_on", "CLIPUV_HLT")
    return icon_kwargs("clipping_mask_off", "CLIPUV_DEHLT")


_INTENT_KEY = "bgp_clip_nodes"
_MANAGED_KEY = "bgp_clip_managed"
_FOLLOWED = (_INTENT_KEY, _MANAGED_KEY)
_ERRORS = (AttributeError, KeyError, ReferenceError, RuntimeError, TypeError, ValueError)


# ---------------------------------------------------------------------------
# Tree helpers
# ---------------------------------------------------------------------------

def _node_by_key(grease_pencil, key):
    for node in _iter_nodes(grease_pencil):
        if node_key(node) == key:
            return node
    return None


def _layers_of(node):
    """Layers a node stands for: itself, or every layer inside a group."""
    if node is None:
        return []
    if not _is_group(node):
        return [node]
    result = []
    for child in tuple(getattr(node, "children", ()) or ()):
        result.extend(_layers_of(child))
    return result


def node_below(node):
    """The node directly below ``node`` in its own group, or None."""
    try:
        return node.prev_node
    except _ERRORS:
        return None


def can_clip(node):
    """True when there is at least one layer below to clip on."""
    return bool(_layers_of(node_below(node)))


def active_node(grease_pencil):
    """The node the native list highlights: the active group or layer."""
    if grease_pencil is None:
        return None
    try:
        group = grease_pencil.layer_groups.active
        if group is not None:
            return group
    except _ERRORS:
        pass
    try:
        return grease_pencil.layers.active
    except _ERRORS:
        return None


# ---------------------------------------------------------------------------
# Stored intent
# ---------------------------------------------------------------------------

def _intent(grease_pencil):
    try:
        return [str(value) for value in grease_pencil.get(_INTENT_KEY, ()) or ()]
    except _ERRORS:
        return []


def _managed(grease_pencil):
    try:
        stored = grease_pencil.get(_MANAGED_KEY)
        return {str(k): [str(v) for v in values] for k, values in (stored or {}).items()}
    except _ERRORS:
        return {}


def _mask_names(layer):
    try:
        return [str(mask.name) for mask in layer.mask_layers]
    except _ERRORS:
        return []


def _natively_clipped(node):
    """A layer clipped by hand (native Masks panel or FBP Layer List)."""
    sources = _layers_of(node_below(node))
    if not sources:
        return False
    for target in _layers_of(node):
        names = set(_mask_names(target))
        if not getattr(target, "use_masks", False) or not all(s.name in names for s in sources):
            return False
    return bool(_layers_of(node))


def is_clipped(grease_pencil, node):
    if node is None:
        return False
    return node_key(node) in _intent(grease_pencil) or _natively_clipped(node)


# ---------------------------------------------------------------------------
# Native mask sync
# ---------------------------------------------------------------------------

def _desired_masks(grease_pencil):
    desired = {}
    for key in _intent(grease_pencil):
        node = _node_by_key(grease_pencil, key)
        if node is None:
            continue
        sources = [layer.name for layer in _layers_of(node_below(node))]
        if not sources:
            continue
        for target in _layers_of(node):
            bucket = desired.setdefault(target.name, [])
            for name in sources:
                if name != target.name and name not in bucket:
                    bucket.append(name)
    return desired


def _follow_renames(grease_pencil, renames):
    """Clipped nodes and the masks made for them keep working after a rename."""
    intent = _intent(grease_pencil)
    if intent:
        grease_pencil[_INTENT_KEY] = [renames.get(key, key) for key in intent]
    managed = _managed(grease_pencil)
    if managed:
        def layer(name):
            return renames.get("L:" + name, "L:" + name)[2:]

        # Blender renames the native masks itself.
        grease_pencil[_MANAGED_KEY] = {
            layer(target): [layer(name) for name in names] for target, names in managed.items()
        }


def sync(grease_pencil):
    """Bring native masks in line with the clipped nodes. Returns True on change."""
    if grease_pencil is None:
        return False
    layer_names.follow(grease_pencil)
    try:
        layers = {layer.name: layer for layer in grease_pencil.layers}
    except _ERRORS:
        return False
    desired = _desired_masks(grease_pencil)
    managed = _managed(grease_pencil)
    new_managed = {}
    changed = False

    for target_name in set(desired) | set(managed):
        target = layers.get(target_name)
        if target is None:
            continue
        want = desired.get(target_name, [])
        had = managed.get(target_name, [])
        present = set(_mask_names(target))
        owned = [name for name in had if name in want and name in present]

        for name in had:
            if name in want or name not in present:
                continue
            try:
                mask = next(m for m in target.mask_layers if m.name == name)
                target.mask_layers.remove(mask)
                changed = True
            except (StopIteration, *_ERRORS):
                pass
        for name in want:
            if name in present:
                continue
            source = layers.get(name)
            if source is None:
                continue
            try:
                target.mask_layers.add(source)
                owned.append(name)
                changed = True
            except _ERRORS:
                pass

        try:
            if want and not target.use_masks:
                target.use_masks = True
                changed = True
            elif not want and had and target.use_masks and not _mask_names(target):
                target.use_masks = False
                changed = True
        except _ERRORS:
            pass
        if owned:
            new_managed[target_name] = owned

    if new_managed != managed:
        try:
            if new_managed:
                grease_pencil[_MANAGED_KEY] = new_managed
            elif _MANAGED_KEY in grease_pencil:
                del grease_pencil[_MANAGED_KEY]
            changed = True
        except _ERRORS:
            pass
    if changed:
        try:
            grease_pencil.update_tag()
        except _ERRORS:
            pass
    return changed


def set_clipping(grease_pencil, node, enabled):
    """Turn clipping on/off for a layer or group and update native masks."""
    layer_names.follow(grease_pencil)
    key = node_key(node)
    intent = [k for k in _intent(grease_pencil) if k != key]
    if enabled:
        intent.append(key)
    else:
        # Also drop a hand-made mask to the node below, so the toggle always
        # turns visible clipping off, as it did in the FBP Layer List.
        source_names = {layer.name for layer in _layers_of(node_below(node))}
        managed = _managed(grease_pencil)
        for target in _layers_of(node):
            names = managed.get(target.name, [])
            managed[target.name] = names + [n for n in source_names if n not in names]
        grease_pencil[_MANAGED_KEY] = managed
    if intent:
        grease_pencil[_INTENT_KEY] = intent
    elif _INTENT_KEY in grease_pencil:
        del grease_pencil[_INTENT_KEY]
    sync(grease_pencil)


# ---------------------------------------------------------------------------
# Operator
# ---------------------------------------------------------------------------

class BGP_OT_ToggleGPNodeClipping(Operator):
    bl_idname = "bgp.toggle_gp_node_clipping"
    bl_label = "Clipping Mask"
    bl_description = (
        "Clip the active layer or group on the layer or group directly below it, "
        "with a native Grease Pencil mask"
    )
    bl_options = {"REGISTER", "UNDO"}

    data_name: StringProperty(options={"SKIP_SAVE", "HIDDEN"})
    node_name: StringProperty(options={"SKIP_SAVE", "HIDDEN"})
    is_group: BoolProperty(options={"SKIP_SAVE", "HIDDEN"})

    @classmethod
    def description(cls, context, properties):
        grease_pencil = bpy.data.grease_pencils.get(getattr(properties, "data_name", "") or "")
        node = None
        if grease_pencil is not None:
            prefix = "G:" if properties.is_group else "L:"
            node = _node_by_key(grease_pencil, prefix + properties.node_name)
        below = node_below(node) if node is not None else None
        if node is None or not can_clip(node):
            return "Clipping Mask: there is no layer below to clip on"
        state = "on" if is_clipped(grease_pencil, node) else "off"
        return f"Clipping Mask ({state}): clip \"{node.name}\" on \"{below.name}\""

    def execute(self, context):
        grease_pencil = bpy.data.grease_pencils.get(self.data_name)
        if grease_pencil is None:
            return {"CANCELLED"}
        node = _node_by_key(grease_pencil, ("G:" if self.is_group else "L:") + self.node_name)
        if node is None:
            return {"CANCELLED"}
        enable = not is_clipped(grease_pencil, node)
        if enable and not can_clip(node):
            self.report({"WARNING"}, "There is no layer below to clip on")
            return {"CANCELLED"}
        set_clipping(grease_pencil, node, enable)
        for area in getattr(context.screen, "areas", ()) if context.screen else ():
            if area.type in {"PROPERTIES", "VIEW_3D", "TOPBAR"}:
                area.tag_redraw()
        return {"FINISHED"}


def draw_clipping_button(layout, grease_pencil):
    """Draw the clipping toggle for the active node; greyed out with nothing below."""
    node = active_node(grease_pencil)
    sub = layout.row()
    clippable = node is not None and can_clip(node)
    sub.enabled = clippable
    active = clippable and is_clipped(grease_pencil, node)
    op = sub.operator(
        BGP_OT_ToggleGPNodeClipping.bl_idname,
        text="",
        depress=active,
        **clipping_mask_icon_kwargs(active),
    )
    op.data_name = getattr(grease_pencil, "name", "") or ""
    op.node_name = getattr(node, "name", "") or "" if node is not None else ""
    op.is_group = bool(node is not None and _is_group(node))


# ---------------------------------------------------------------------------
# Layers panel: same layout as Blender 5.3, plus the Clipping Mask button
# ---------------------------------------------------------------------------

_ORIGINAL_ATTR = "_bgp_original_draw_settings"


def _draw_settings(cls, layout, grease_pencil):
    layer = grease_pencil.layers.active
    is_layer_active = layer is not None
    is_group_active = grease_pencil.layer_groups.active is not None

    row = layout.row()
    row.template_grease_pencil_layer_tree()

    col = row.column()
    sub = col.column(align=True)
    sub.operator_context = 'EXEC_DEFAULT'
    sub.operator("grease_pencil.layer_add", icon='ADD', text="")
    sub.operator("grease_pencil.layer_group_add", icon='NEWFOLDER', text="")
    sub.separator()

    if is_layer_active:
        sub.operator("grease_pencil.layer_remove", icon='REMOVE', text="")
    if is_group_active:
        sub.operator("grease_pencil.layer_group_remove", icon='REMOVE', text="").keep_children = True

    sub.separator()

    sub.menu("GREASE_PENCIL_MT_grease_pencil_add_layer_extra", icon='DOWNARROW_HLT', text="")

    col.separator()

    sub = col.column(align=True)
    sub.operator("grease_pencil.layer_move", icon='TRIA_UP', text="").direction = 'UP'
    sub.operator("grease_pencil.layer_move", icon='TRIA_DOWN', text="").direction = 'DOWN'

    col.separator()
    try:
        draw_clipping_button(col, grease_pencil)
    except _ERRORS:
        pass

    if not is_layer_active:
        return

    layout.use_property_split = True
    layout.use_property_decorate = True
    col = layout.column(align=True)

    row = layout.row(align=True)
    row.prop(layer, "blend_mode", text="Blend Mode")

    row = layout.row(align=True)
    row.prop(layer, "opacity", text="Opacity", slider=True)

    row = layout.row(align=True)
    row.prop(layer, "use_lights", text="Lights")


def _layers_panel():
    return getattr(bpy.types, "DATA_PT_grease_pencil_layers", None)


def _install_panel_override():
    panel = _layers_panel()
    if panel is None:
        return
    if _ORIGINAL_ATTR not in panel.__dict__:
        original = panel.__dict__.get("draw_settings")
        if original is None:
            return
        # Kept on the Blender class so an add-on reload never mistakes our
        # own override for Blender's original.
        setattr(panel, _ORIGINAL_ATTR, original)
    panel.draw_settings = classmethod(_draw_settings)


def _remove_panel_override():
    panel = _layers_panel()
    if panel is None or _ORIGINAL_ATTR not in panel.__dict__:
        return
    panel.draw_settings = panel.__dict__[_ORIGINAL_ATTR]
    delattr(panel, _ORIGINAL_ATTR)


# ---------------------------------------------------------------------------
# Keep masks linked when layers move
# ---------------------------------------------------------------------------

_SYNCING = False


@bpy.app.handlers.persistent
def _on_depsgraph_update(scene, depsgraph):
    global _SYNCING
    if _SYNCING:
        return
    try:
        updated = {
            update.id.original
            for update in depsgraph.updates
            if isinstance(update.id, bpy.types.GreasePencil)
        }
    except _ERRORS:
        return
    if not updated:
        return
    _SYNCING = True
    try:
        for grease_pencil in updated:
            try:
                if _INTENT_KEY in grease_pencil or _MANAGED_KEY in grease_pencil:
                    sync(grease_pencil)
            except _ERRORS:
                continue
    finally:
        _SYNCING = False


CLASSES = (BGP_OT_ToggleGPNodeClipping,)


def register():
    register_classes(CLASSES)
    layer_names.add_follower(_FOLLOWED, _follow_renames)
    _install_panel_override()
    # Replaces a stale generation left by an interrupted reload, not only an
    # identical function object.
    append_handler_once(bpy.app.handlers.depsgraph_update_post, _on_depsgraph_update)


def unregister():
    remove_handlers_by_name(bpy.app.handlers.depsgraph_update_post, _on_depsgraph_update.__name__)
    _remove_panel_override()
    layer_names.remove_follower(_FOLLOWED)
    unregister_classes(CLASSES)
