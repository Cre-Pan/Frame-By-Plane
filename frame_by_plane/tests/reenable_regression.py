"""Frame By Plane survives a file load and a disable/enable in one session.

    blender -b --factory-startup --python-exit-code 1 \
        --python frame_by_plane/tests/reenable_regression.py

- Re-enabling (what an extension update does) registers the custom
  compositor nodes again: Blender 5.3 swaps the Python class behind
  ``CompositorNodeCustomGroup`` when a subclass is (un)registered, and the old
  classes failed with "expected CompositorNodeCustomGroup subclass".
- The Frame Stack depsgraph handler is persistent, so it is still there after
  opening another file.
"""

import os
import sys
import traceback

import addon_utils
import bpy

PACKAGE = os.environ.get("FBP_TEST_PACKAGE", "bl_ext.user_default.frame_by_plane")
def _handler_names(handlers):
    return {getattr(handler, "__name__", "") for handler in handlers}


def _compositor_nodes_registered():
    module = sys.modules.get(f"{PACKAGE}.compositor")
    cls = getattr(module, "FBP_CompositorLayersNode", None) if module else None
    return bool(cls is not None and getattr(cls, "is_registered", False))


def main():
    addon_utils.enable(PACKAGE, default_set=True, handle_error=None)
    assert _compositor_nodes_registered(), "compositor nodes missing after the first enable"

    assert "fbp_frame_stack_depsgraph_update" in _handler_names(bpy.app.handlers.depsgraph_update_post)
    bpy.ops.wm.read_homefile(use_empty=True)
    assert "fbp_frame_stack_depsgraph_update" in _handler_names(bpy.app.handlers.depsgraph_update_post), (
        "Frame Stack handler dropped by a file load"
    )

    # Any operator before the toggle: the swap does not happen on a bare enable.
    bpy.ops.mesh.primitive_cube_add()
    for attempt in range(2):
        addon_utils.disable(PACKAGE, default_set=True)
        module = addon_utils.enable(PACKAGE, default_set=True, handle_error=None)
        assert module is not None, f"re-enable {attempt + 1} failed"
        assert _compositor_nodes_registered(), f"compositor nodes missing after re-enable {attempt + 1}"

    # The swap itself, in a background session too: a class defined before
    # another subclass of the same base was registered.
    registration = sys.modules[f"{PACKAGE}.registration"]

    class FBPTEST_FirstNode(bpy.types.CompositorNodeCustomGroup):
        bl_idname = "FBPTESTFirstNode"
        bl_label = "First"

    class FBPTEST_SecondNode(bpy.types.CompositorNodeCustomGroup):
        bl_idname = "FBPTESTSecondNode"
        bl_label = "Second"

    registration.register_classes((FBPTEST_FirstNode,))
    print("FBPTEST base swapped:", FBPTEST_SecondNode.__bases__[0] is not bpy.types.CompositorNodeCustomGroup)
    try:
        registration.register_classes((FBPTEST_SecondNode,))
        assert FBPTEST_SecondNode.is_registered, "second custom group node not registered"
    finally:
        registration.unregister_classes((FBPTEST_FirstNode, FBPTEST_SecondNode))
    print("FBPTEST reenable: PASS")


try:
    main()
except Exception:
    traceback.print_exc()
    sys.exit(1)
