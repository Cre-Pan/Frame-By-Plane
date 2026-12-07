"""Shared visual language for Frame By Plane user interfaces.

The add-on is exposed in several Blender regions (3D View, Tool Properties,
Modifiers, Output, Camera Data and Preferences).  These helpers keep spacing,
empty states, section headers and list heights consistent without coupling UI
code to operators or scene logic.
"""

FBP_UI_GAP_SECTION = 0.35
FBP_UI_ROW_SCALE = 1.0
FBP_UI_LIST_MIN_ROWS = 7
FBP_UI_COMPACT_WIDTH = 360.0


def configure_layout(layout, *, property_split=False, decorate=False):
    """Apply the common Frame By Plane layout policy and return *layout*."""
    try:
        layout.use_property_split = bool(property_split)
    except (AttributeError, TypeError):
        pass
    try:
        layout.use_property_decorate = bool(decorate)
    except (AttributeError, TypeError):
        pass
    return layout


def _has_native_multiline():
    """True on Blender builds whose ``UILayout`` has ``label_multiline`` (5.3+).

    Checked on the type, not on the layout: a recording layout (native effect
    controls) accepts any call and would replay one Blender 5.2 lacks.
    """
    try:
        import bpy
    except ImportError:
        return True
    return "label_multiline" in bpy.types.UILayout.bl_rna.functions


def label_multiline(layout, text, *, icon=None, width=58):
    """Draw ``text`` wrapped to the region width.

    Blender 5.3 wraps the label itself (``UILayout.label_multiline``); Blender
    5.2 has no such call, so the text is split into ``width``-character lines
    with the icon on the first one and a blank icon on the others.
    """
    text = " ".join(str(text or "").split())
    if not text:
        return
    native = getattr(layout, "label_multiline", None) if _has_native_multiline() else None
    if native is not None:
        if icon:
            native(text=text, icon=icon)
        else:
            native(text=text)
        return
    import textwrap

    lines = textwrap.wrap(text, width=max(12, int(width))) or [text]
    if len(lines) > 1:
        # One label per line: stack them even when ``layout`` is a row.
        layout = layout.column(align=True)
    for index, line in enumerate(lines):
        if not icon:
            layout.label(text=line)
        else:
            layout.label(text=line, icon=icon if index == 0 else "BLANK1")


def section_gap(layout, factor=FBP_UI_GAP_SECTION):
    """Insert the standard vertical gap between logical sections."""
    layout.separator(factor=float(factor))


def section_header(
    layout,
    title,
    *,
    icon="NONE",
    icon_value=0,
    count=None,
    suffix="",
    scale=FBP_UI_ROW_SCALE,
    align=False,
):
    """Draw a lightweight, non-boxed section header with optional count."""
    # Layouts that leave out settings (modifier panels) drop a section whose
    # settings are all gone: they need to know where each one starts.
    mark_section = getattr(layout, "fbp_mark_section", None)
    if mark_section is not None:
        mark_section()
    row = layout.row(align=bool(align))
    row.scale_y = float(scale)
    label = str(title or "Settings")
    if count is not None:
        label = f"{label} · {int(count)}"
    if suffix:
        label = f"{label} {suffix}"
    if int(icon_value or 0) > 0:
        row.label(text=label, icon_value=int(icon_value))
    else:
        row.label(text=label, icon=str(icon or "NONE"))
    return row


def hint_row(layout, text, *, icon="INFO", alert=False, disabled=True):
    """Draw a consistent one-line hint/status row."""
    row = layout.row(align=False)
    row.alert = bool(alert)
    if disabled and not alert:
        row.enabled = False
    # Wrapped, not cut: in a narrow sidebar a one-line hint used to end in
    # "...". Blender 5.3 wraps to the region; 5.2 splits by an estimate of it.
    label_multiline(row, str(text or ""), icon=str(icon or "BLANK1"), width=_region_characters())
    return row


def _region_characters():
    """About how many label characters fit across the current region."""
    try:
        import bpy

        region = bpy.context.region
        scale = float(bpy.context.preferences.system.ui_scale or 1.0)
        return max(20, int(float(region.width) / (7.0 * scale)) - 6)
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return 58


def empty_state(layout, title, detail="", *, icon="INFO", boxed=True):
    """Draw the same compact empty-state treatment in every editor."""
    target = layout.box() if boxed else layout.column(align=False)
    configure_layout(target)
    row = target.row(align=False)
    row.label(text=str(title or "Nothing to show"), icon=str(icon or "INFO"))
    if detail:
        hint_row(target, detail, icon="BLANK1", disabled=True)
    return target


def list_rows(item_count, *, minimum=FBP_UI_LIST_MIN_ROWS, maximum=14):
    """Return a stable UIList height bounded by the shared style constants."""
    return max(int(minimum), min(int(maximum), max(int(item_count or 0), 1)))


def _ui_metrics(context, default=420.0):
    """Return ``(scale, logical width)`` for one editor region.

    Plain arithmetic on a few preferences: cheaper than any cache key.
    """
    try:
        system = context.preferences.system
        scale = max(0.5, float(system.ui_scale or 1.0) * float(system.pixel_size or 1.0))
    except (AttributeError, TypeError, ValueError):
        scale = 1.0
    try:
        width = float(context.region.width or 0.0)
    except (AttributeError, ReferenceError, TypeError, ValueError):
        width = 0.0
    if width <= 0.0:
        width = float(default)
    return (scale, width / scale)


def ui_scale(context):
    """Return Blender's effective interface scale without assuming a UI region."""
    return _ui_metrics(context)[0]


def logical_region_width(context, default=420.0):
    """Return region width normalized for UI scale and high-DPI pixel size."""
    return _ui_metrics(context, default)[1]


# Frame By Plane intentionally uses one Comfortable UI density.  Keeping this
# as constants avoids evaluating dead Compact/Automatic branches on every draw.
FBP_UI_COMFORTABLE_THRESHOLD_SCALE = 1.18
FBP_UI_COMFORTABLE_ROW_SCALE = 1.08


def _density_threshold(_context, threshold):
    return float(threshold) * FBP_UI_COMFORTABLE_THRESHOLD_SCALE


def _density_row_scale(_context):
    return FBP_UI_COMFORTABLE_ROW_SCALE


def is_compact(context, threshold=FBP_UI_COMPACT_WIDTH):
    """True when the current editor region should use vertically stacked controls."""
    return logical_region_width(context) < _density_threshold(context, threshold)


def adaptive_row(
    layout,
    context,
    *,
    align=False,
    scale=FBP_UI_ROW_SCALE,
    threshold=FBP_UI_COMPACT_WIDTH,
):
    """Return a row in normal regions and a column in compact regions.

    Blender layouts expose the same ``prop``/``operator`` methods on rows and
    columns, so callers can keep one code path while avoiding clipped labels.
    """
    target = (
        layout.column(align=bool(align))
        if is_compact(context, threshold=threshold)
        else layout.row(align=bool(align))
    )
    target.scale_y = float(scale) * _density_row_scale(context)
    return target


def selection_status(layout, selected, *, noun="layer", icon="RESTRICT_SELECT_OFF"):
    """Show a compact, shared multi-selection status only when it adds context."""
    count = int(selected or 0)
    if count <= 1:
        return None
    suffix = noun if count == 1 else f"{noun}s"
    return hint_row(
        layout,
        f"Editing {count} selected {suffix}",
        icon=icon,
        disabled=True,
    )


def property_split_row(layout, label, *, align=True, factor=0.4):
    """Return the value column of a Blender-style label/value row.

    Enum buttons drawn with ``prop_enum`` do not take part in
    ``use_property_split``; this draws the same right-aligned label column so
    they line up with the regular split properties around them.
    """
    split = layout.split(factor=float(factor), align=True)
    left = split.row(align=True)
    left.alignment = 'RIGHT'
    left.label(text=str(label or ""))
    row = split.row(align=bool(align))
    # The value column must not split again inside a property-split layout.
    row.use_property_split = False
    return row
