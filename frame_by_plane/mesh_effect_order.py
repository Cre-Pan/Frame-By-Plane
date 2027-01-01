"""Which 3D effects can follow which, and what to say when two cannot.

Blender evaluates the stack from the bottom row up. An effect that lays a new
mesh over the plane only finds the plane: what an earlier effect built beside
it is gone. The stages below are the order in which all of them survive. A new
effect is placed by them; rows the artist moves stay where they are.
"""

from .effects_registry import (
    FBP_EFFECT_ACCORDION_FOLD,
    FBP_EFFECT_CRYSTAL,
    FBP_EFFECT_CUTOUT_OUTLINE,
    FBP_EFFECT_FELT_FUZZ,
    FBP_EFFECT_FIBER_TUFTS,
    FBP_EFFECT_FRAME_STACK,
    FBP_EFFECT_GLASS,
    FBP_EFFECT_IMAGE_RELIEF,
    FBP_EFFECT_KINETIC_TILES,
    FBP_EFFECT_KNIT_CROCHET,
    FBP_EFFECT_LAYERED_ECHO,
    FBP_EFFECT_MESH_WIGGLE,
    FBP_EFFECT_PAPER_SHARDS,
    FBP_EFFECT_SCULPT_WAVES,
    FBP_EFFECT_SPHERE_SCREEN,
    FBP_EFFECT_STOP_MOTION_CRUMPLE,
    FBP_EFFECT_SURFACE_CONFORM,
    FBP_EFFECT_TEXT_MATRIX,
    FBP_EFFECT_THICKNESS,
    FBP_EFFECT_WIND_BENDER,
    fbp_effect_definition,
    fbp_normalize_effect_id,
)

# They only move the vertices they find, so they work anywhere except under
# Surface Conform, which takes the height from its target.
FBP_MESH_DEFORM_EFFECTS = frozenset({
    FBP_EFFECT_MESH_WIGGLE, FBP_EFFECT_STOP_MOTION_CRUMPLE, FBP_EFFECT_WIND_BENDER,
})
# They lay a new mesh over the plane.
FBP_MESH_REBUILD_EFFECTS = frozenset({
    FBP_EFFECT_SURFACE_CONFORM, FBP_EFFECT_IMAGE_RELIEF, FBP_EFFECT_SCULPT_WAVES,
    FBP_EFFECT_ACCORDION_FOLD, FBP_EFFECT_CRYSTAL, FBP_EFFECT_KINETIC_TILES, FBP_EFFECT_GLASS,
})
# They add something beside the plane.
FBP_MESH_ADD_EFFECTS = frozenset({
    FBP_EFFECT_THICKNESS, FBP_EFFECT_CUTOUT_OUTLINE, FBP_EFFECT_FELT_FUZZ,
    FBP_EFFECT_FIBER_TUFTS, FBP_EFFECT_PAPER_SHARDS, FBP_EFFECT_FRAME_STACK,
})
# They take the plane away and draw the image with their own pieces.
FBP_MESH_REPLACE_EFFECTS = frozenset({
    FBP_EFFECT_TEXT_MATRIX, FBP_EFFECT_SPHERE_SCREEN, FBP_EFFECT_KNIT_CROCHET,
})
# The image ends up on separate pieces, which Blender's Lattice cannot bend.
FBP_MESH_PIECE_EFFECTS = FBP_MESH_REPLACE_EFFECTS | {
    FBP_EFFECT_FELT_FUZZ, FBP_EFFECT_FIBER_TUFTS, FBP_EFFECT_PAPER_SHARDS,
    FBP_EFFECT_FRAME_STACK, FBP_EFFECT_LAYERED_ECHO,
}

_STAGES = {
    FBP_EFFECT_SURFACE_CONFORM: 0,
    FBP_EFFECT_IMAGE_RELIEF: 1,
    FBP_EFFECT_SCULPT_WAVES: 1,
    FBP_EFFECT_ACCORDION_FOLD: 1,
    FBP_EFFECT_CRYSTAL: 2,
    FBP_EFFECT_KINETIC_TILES: 3,
    FBP_EFFECT_GLASS: 4,
    FBP_EFFECT_THICKNESS: 5,
    FBP_EFFECT_CUTOUT_OUTLINE: 5,
    FBP_EFFECT_FRAME_STACK: 6,
    # Copied by Frame Stack, thousands of strands per frame fill the memory.
    FBP_EFFECT_FELT_FUZZ: 7,
    FBP_EFFECT_FIBER_TUFTS: 7,
    FBP_EFFECT_PAPER_SHARDS: 7,
    FBP_EFFECT_TEXT_MATRIX: 8,
    FBP_EFFECT_SPHERE_SCREEN: 8,
    FBP_EFFECT_KNIT_CROCHET: 8,
}


def fbp_mesh_effect_runs_before(effect_id, other_id):
    """True when ``effect_id`` has to be evaluated before ``other_id``."""
    if effect_id == other_id or FBP_EFFECT_LAYERED_ECHO in (effect_id, other_id):
        # Array copies the finished layer.
        return effect_id != other_id and other_id == FBP_EFFECT_LAYERED_ECHO
    if effect_id == FBP_EFFECT_SURFACE_CONFORM and other_id in FBP_MESH_DEFORM_EFFECTS:
        return True
    return (
        effect_id in _STAGES and other_id in _STAGES
        and _STAGES[effect_id] < _STAGES[other_id]
    )


def fbp_place_new_mesh_effect(order, effect_ids, effect_id):
    """Return the stack ``order`` (top first) with a new effect where it works.

    ``effect_ids`` names the effect of each row. The row moves as little as
    possible, and no other row changes place.
    """
    order, ids = list(order), list(effect_ids)
    if effect_id not in ids or fbp_effect_definition(effect_id).get("kind") != "GEOMETRY":
        return order
    source = ids.index(effect_id)
    token = order.pop(source)
    ids.pop(source)
    mesh = [fbp_effect_definition(item).get("kind") == "GEOMETRY" for item in ids]
    # Rows it must stay under, and rows it must stay over.
    under = [i for i, item in enumerate(ids) if mesh[i] and fbp_mesh_effect_runs_before(effect_id, item)]
    over = [i for i, item in enumerate(ids) if mesh[i] and fbp_mesh_effect_runs_before(item, effect_id)]
    target = source
    if over:
        target = min(target, over[0])
    if under:
        target = max(target, under[-1] + 1)
    order.insert(target, token)
    return order


# These find nothing in separate pieces, and leave nothing of them. The other
# rebuilding effects hand the pieces on.
_PIECES_LOST_ABOVE = frozenset({FBP_EFFECT_SURFACE_CONFORM, FBP_EFFECT_CRYSTAL, FBP_EFFECT_GLASS})
# Waves and folds still move separate pieces; these need the plane.
_NEED_PLANE = (
    FBP_MESH_ADD_EFFECTS | FBP_MESH_REBUILD_EFFECTS
) - {FBP_EFFECT_SCULPT_WAVES, FBP_EFFECT_ACCORDION_FOLD, FBP_EFFECT_THICKNESS}


def fbp_mesh_effect_conflict(effect_id, stack_ids):
    """Explain why an effect does nothing where it stands.

    ``stack_ids`` lists the visible effects, top row first. Returns
    ``(reason, other_id)``:

    * ``"MOVE_UP"``: a row above rebuilds the plane without it;
    * ``"MOVE_DOWN"``: a row below took the plane away;
    * ``"EXCLUSIVE"``: no order shows both;
    * ``""``: nothing wrong.
    """
    effect_id = fbp_normalize_effect_id(effect_id)
    ids = [fbp_normalize_effect_id(item) for item in stack_ids]
    if effect_id not in ids:
        return "", ""
    row = ids.index(effect_id)
    above, below = ids[:row][::-1], ids[row + 1:]

    def first(items, group):
        return next((item for item in items if item in group), "")

    replaced_below = first(below, FBP_MESH_REPLACE_EFFECTS)
    if effect_id == FBP_EFFECT_THICKNESS:
        other = first(above + below, FBP_MESH_REPLACE_EFFECTS)
        if other:
            return "EXCLUSIVE", other
    if effect_id in FBP_MESH_REPLACE_EFFECTS and replaced_below:
        return "EXCLUSIVE", replaced_below
    lost_above = ""
    if effect_id in FBP_MESH_ADD_EFFECTS:
        lost_above = first(above, FBP_MESH_REBUILD_EFFECTS)
    elif effect_id in FBP_MESH_REPLACE_EFFECTS or effect_id == FBP_EFFECT_LAYERED_ECHO:
        lost_above = first(above, _PIECES_LOST_ABOVE)
    elif effect_id in FBP_MESH_DEFORM_EFFECTS:
        lost_above = first(above, {FBP_EFFECT_SURFACE_CONFORM})
    if lost_above:
        return "MOVE_UP", lost_above
    if effect_id in _NEED_PLANE and replaced_below:
        return "MOVE_DOWN", replaced_below
    return "", ""
