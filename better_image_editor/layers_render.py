"""Merging paint layers: blend modes, masks, clipping masks and lock alpha.

One set of rules, written twice: on the GPU (what the Image Editor shows while
painting, and the composite written into the image) and with NumPy (Blender
started without a window, where there is no GPU).

Colors are merged in the display encoding (sRGB), with straight alpha in and
premultiplied alpha out, the way painting programs merge 8 bit images. For a
layer with color ``Cs`` and alpha ``as`` over the merged color ``Cb`` with
alpha ``ab``::

    as  = layer alpha x opacity x mask x clipping base alpha
    Cs' = (1 - ab) Cs + ab B(Cb, Cs)          B: the blend mode
    out = as Cs' + (1 - as) ab Cb             (premultiplied)
    a   = as + (1 - as) ab

A clipped layer only shows where the layer it clips on (the first unclipped
layer below it) has pixels: its alpha is multiplied by that layer's alpha and
mask. When the base layer is hidden, the layers clipped on it are hidden too.
A layer with Lock Alpha keeps the alpha it had before the stroke.
"""

from __future__ import annotations

import blf
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix

from . import editing, raster
from ._shared.lazy_numpy import np
from ._shared.log import warn_once

BLEND_MODES = (
    ("NORMAL", "Normal", "The layer covers what is below"),
    ("MULTIPLY", "Multiply", "Darken: multiply the colors"),
    ("SCREEN", "Screen", "Lighten: the inverse of Multiply"),
    ("OVERLAY", "Overlay", "Multiply the darks and Screen the lights of the layers below"),
    ("DARKEN", "Darken", "Keep the darker color"),
    ("LIGHTEN", "Lighten", "Keep the lighter color"),
    ("ADD", "Add", "Add the colors"),
    ("SUBTRACT", "Subtract", "Subtract the layer's color"),
    ("DIFFERENCE", "Difference", "Difference of the colors"),
)
BLEND_INDEX = {identifier: index for index, (identifier, _name, _description) in enumerate(BLEND_MODES)}
BLEND_SHORT = {
    "MULTIPLY": "Mul", "SCREEN": "Scr", "OVERLAY": "Ovl", "DARKEN": "Dark", "LIGHTEN": "Light",
    "ADD": "Add", "SUBTRACT": "Sub", "DIFFERENCE": "Diff",
}


# -- which layers draw, and how ------------------------------------------------------


class Step:
    """One layer to merge, bottom first."""

    __slots__ = ("layer", "image", "mask", "base", "base_mask", "lock")

    def __init__(self, layer, image, mask, base, base_mask, lock):
        self.layer = layer
        self.image = image
        self.mask = mask
        self.base = base
        self.base_mask = base_mask
        self.lock = lock


def _size_ok(image, size):
    try:
        return image is not None and tuple(image.size) == size
    except (AttributeError, ReferenceError):
        return False


def layer_mask(layer, size):
    mask = getattr(layer, "mask", None)
    if not getattr(layer, "use_mask", False) or not _size_ok(mask, size):
        return None
    return mask


class GroupStep:
    """A group: its layers merged on their own, then merged as one layer."""

    __slots__ = ("layer", "steps")

    def __init__(self, layer, steps):
        self.layer = layer
        self.steps = steps


def is_group(layer):
    return getattr(layer, "kind", "LAYER") == "GROUP"


def _layer_steps(layers, size, lock_alpha):
    """Steps for ``layers`` (bottom first) of one level: the document or a group."""
    steps = []
    base = None  # (layer, visible) of the last unclipped layer
    for layer, children in layers:
        if children is not None:
            base = None  # nothing clips on a group
            if layer.visible and layer.opacity > 0.0:
                inner = _layer_steps(children, size, lock_alpha)
                if inner:
                    steps.append(GroupStep(layer, inner))
            continue
        image = layer.image
        usable = _size_ok(image, size)
        clipped = bool(layer.clipping) and base is not None
        if not clipped:
            base = (layer, bool(layer.visible) and usable)
        if not layer.visible or layer.opacity <= 0.0 or not usable:
            continue
        lock = lock_alpha(image) if (lock_alpha is not None and layer.lock_alpha) else None
        if clipped:
            base_layer, base_visible = base
            if not base_visible:
                continue
            steps.append(Step(layer, image, layer_mask(layer, size), base_layer.image, layer_mask(base_layer, size), lock))
        else:
            steps.append(Step(layer, image, layer_mask(layer, size), None, None, lock))
    return steps


def plan(document, lock_alpha=None):
    """What to merge for ``document``, bottom first: ``Step`` for a layer,
    ``GroupStep`` for a group. ``lock_alpha(image)`` gives the alpha a
    locked layer keeps (or None)."""
    size = tuple(document.size)
    top_level = []
    pending = {}
    for layer in reversed(document.bie_layers):
        parent = str(getattr(layer, "parent", "") or "")
        if is_group(layer):
            top_level.append((layer, pending.pop(str(layer.uid), [])))
        elif parent:
            pending.setdefault(parent, []).append((layer, None))
        else:
            top_level.append((layer, None))
    # Layers whose group is gone merge as if they were not in one.
    for orphans in pending.values():
        top_level.extend(orphans)
    return _layer_steps(top_level, size, lock_alpha)


# -- NumPy ----------------------------------------------------------------------------


def read_straight(image):
    """Straight alpha pixels of ``image`` in the display encoding."""
    pixels = editing.read_pixels(image)
    alpha = pixels[..., 3:4]
    if editing.premultiplied(image):
        pixels[..., :3] = np.where(alpha > 1.0e-6, pixels[..., :3] / np.where(alpha > 1.0e-6, alpha, 1.0), 0.0)
    if editing.encoding(image) == "LINEAR":
        pixels[..., :3] = raster.linear_to_srgb_array(pixels[..., :3])
    return pixels


def write_premultiplied(image, work):
    """Write premultiplied display-encoded pixels into ``image``."""
    pixels = np.array(work, dtype=np.float32, copy=True)
    alpha = pixels[..., 3:4]
    straight = np.where(alpha > 1.0e-6, pixels[..., :3] / np.where(alpha > 1.0e-6, alpha, 1.0), 0.0)
    if editing.encoding(image) == "LINEAR":
        straight = raster.srgb_to_linear_array(straight)
    pixels[..., :3] = straight * alpha if editing.premultiplied(image) else straight
    editing.write_pixels(image, pixels)


def write_straight(image, straight):
    pixels = np.array(straight, dtype=np.float32, copy=True)
    pixels[..., :3] *= pixels[..., 3:4]
    write_premultiplied(image, pixels)


def mask_values(image):
    pixels = editing.read_pixels(image)
    return pixels[..., :3].mean(axis=-1) * pixels[..., 3]


def blend_colors(mode, cb, cs):
    if mode == "MULTIPLY":
        return cb * cs
    if mode == "SCREEN":
        return cb + cs - cb * cs
    if mode == "OVERLAY":
        return np.where(cb <= 0.5, 2.0 * cb * cs, 1.0 - 2.0 * (1.0 - cb) * (1.0 - cs))
    if mode == "DARKEN":
        return np.minimum(cb, cs)
    if mode == "LIGHTEN":
        return np.maximum(cb, cs)
    if mode == "ADD":
        return np.minimum(cb + cs, 1.0)
    if mode == "SUBTRACT":
        return np.maximum(cb - cs, 0.0)
    if mode == "DIFFERENCE":
        return np.abs(cb - cs)
    return cs


def merge_step(result, source, alpha, mode):
    """Blend straight ``source`` colors with ``alpha`` (h, w) over the
    premultiplied ``result`` in place."""
    ab = result[..., 3:4]
    cb = np.where(ab > 1.0e-6, result[..., :3] / np.where(ab > 1.0e-6, ab, 1.0), 0.0)
    cs = source[..., :3]
    mixed = (1.0 - ab) * cs + ab * blend_colors(mode, cb, cs)
    a = alpha[..., None]
    result[..., :3] = a * mixed + (1.0 - a) * result[..., :3]
    result[..., 3:4] = a + (1.0 - a) * ab


def _cpu_merge(steps, shape):
    result = np.zeros(shape, dtype=np.float32)
    for step in steps:
        if isinstance(step, GroupStep):
            inner = _cpu_merge(step.steps, shape)
            alpha = inner[..., 3]
            source = np.array(inner, copy=True)
            source[..., :3] = np.where(alpha[..., None] > 1.0e-6, inner[..., :3] / np.where(alpha[..., None] > 1.0e-6, alpha[..., None], 1.0), 0.0)
            merge_step(result, source, alpha * np.float32(step.layer.opacity), step.layer.blend_mode)
            continue
        source = read_straight(step.image)
        alpha = source[..., 3] if step.lock is None else step.lock.array
        alpha = alpha * np.float32(step.layer.opacity)
        if step.mask is not None:
            alpha = alpha * mask_values(step.mask)
        if step.base is not None:
            base_alpha = read_straight(step.base)[..., 3]
            if step.base_mask is not None:
                base_alpha = base_alpha * mask_values(step.base_mask)
            alpha = alpha * base_alpha
        merge_step(result, source, alpha, step.layer.blend_mode)
    return result


def cpu_composite(document, lock_alpha=None):
    width, height = (int(v) for v in document.size)
    return _cpu_merge(plan(document, lock_alpha), (height, width, 4))


# -- GPU ------------------------------------------------------------------------------

_VERTEX = """
void main()
{
    uv = texCoord;
    gl_Position = mvp * vec4(pos, 0.0, 1.0);
}
"""

_FRAGMENT = """
vec3 to_srgb(vec3 c)
{
    c = max(c, vec3(0.0));
    return mix(c * 12.92, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(vec3(0.0031308), c));
}

vec3 to_linear(vec3 c)
{
    c = max(c, vec3(0.0));
    return mix(c / 12.92, pow((c + 0.055) / 1.055, vec3(2.4)), step(vec3(0.04045), c));
}

vec4 straight(vec4 texel, int encoding)
{
    return vec4(encoding == 2 ? to_srgb(texel.rgb) : texel.rgb, clamp(texel.a, 0.0, 1.0));
}

float mask_value(vec4 texel)
{
    return clamp(dot(texel.rgb, vec3(1.0 / 3.0)) * texel.a, 0.0, 1.0);
}

vec3 blend_colors(int mode, vec3 cb, vec3 cs)
{
    if (mode == 1) return cb * cs;
    if (mode == 2) return cb + cs - cb * cs;
    if (mode == 3) return mix(2.0 * cb * cs, 1.0 - 2.0 * (1.0 - cb) * (1.0 - cs), step(vec3(0.5) + 1e-6, cb));
    if (mode == 4) return min(cb, cs);
    if (mode == 5) return max(cb, cs);
    if (mode == 6) return min(cb + cs, vec3(1.0));
    if (mode == 7) return max(cb - cs, vec3(0.0));
    if (mode == 8) return abs(cb - cs);
    return cs;
}

void main()
{
    if (pass_kind == 0) {
        /* checkerboard under the image */
        vec2 cell = floor(gl_FragCoord.xy / 8.0);
        float k = mod(cell.x + cell.y, 2.0);
        fragColor = vec4(to_linear(vec3(mix(0.4, 0.5, k))), 1.0);
        return;
    }
    if (pass_kind == 1) {
        /* a premultiplied result, drawn as it is */
        fragColor = texture(dst, uv);
        return;
    }
    if (pass_kind == 3) {
        /* the composite on screen: the editor's frame buffer takes linear colors */
        vec4 color = texture(dst, uv);
        vec3 rgb = color.a > 1e-6 ? color.rgb / color.a : vec3(0.0);
        fragColor = vec4(to_linear(rgb) * color.a, color.a);
        return;
    }
    vec4 below = texture(dst, uv);
    vec4 source = straight(texture(src, uv), src_encoding);
    if ((flags & 16) != 0) {
        /* a merged group: premultiplied, already display encoded */
        vec4 texel = texture(src, uv);
        source = vec4(texel.a > 1e-6 ? texel.rgb / texel.a : vec3(0.0), clamp(texel.a, 0.0, 1.0));
    }
    float alpha = (flags & 4) != 0 ? texture(lock_alpha, uv).r : source.a;
    alpha *= opacity;
    if ((flags & 1) != 0) {
        alpha *= mask_value(texture(mask, uv));
    }
    if ((flags & 2) != 0) {
        float base_alpha = straight(texture(base, uv), base_encoding).a;
        if ((flags & 8) != 0) {
            base_alpha *= mask_value(texture(base_mask, uv));
        }
        alpha *= base_alpha;
    }
    vec3 cb = below.a > 1e-6 ? below.rgb / below.a : vec3(0.0);
    vec3 mixed = (1.0 - below.a) * source.rgb + below.a * blend_colors(blend, cb, source.rgb);
    fragColor = vec4(alpha * mixed + (1.0 - alpha) * below.rgb, alpha + (1.0 - alpha) * below.a);
}
"""

def _uniform_int(program, name, value):
    # The GLSL compiler drops uniforms a pass does not read: skip those.
    try:
        program.uniform_int(name, value)
    except ValueError:
        pass


def _uniform_float(program, name, value):
    try:
        program.uniform_float(name, value)
    except ValueError:
        pass


def _uniform_sampler(program, name, value):
    try:
        program.uniform_sampler(name, value)
    except ValueError:
        pass


_GPU = {"shader": None, "failed": False, "white": None, "offscreens": {}, "locks": {}}


def shader():
    if _GPU["shader"] is not None or _GPU["failed"]:
        return _GPU["shader"]
    try:
        interface = gpu.types.GPUStageInterfaceInfo("bie_layers_interface")
        interface.smooth("VEC2", "uv")
        info = gpu.types.GPUShaderCreateInfo()
        info.push_constant("MAT4", "mvp")
        info.push_constant("INT", "pass_kind")
        info.push_constant("INT", "blend")
        info.push_constant("INT", "flags")
        info.push_constant("INT", "src_encoding")
        info.push_constant("INT", "base_encoding")
        info.push_constant("FLOAT", "opacity")
        for slot, name in enumerate(("dst", "src", "mask", "base", "base_mask", "lock_alpha")):
            info.sampler(slot, "FLOAT_2D", name)
        info.vertex_in(0, "VEC2", "pos")
        info.vertex_in(1, "VEC2", "texCoord")
        info.vertex_out(interface)
        info.fragment_out(0, "VEC4", "fragColor")
        info.vertex_source(_VERTEX)
        info.fragment_source(_FRAGMENT)
        _GPU["shader"] = gpu.shader.create_from_info(info)
    except Exception as exc:  # shader compilers raise plain Exception
        _GPU["failed"] = True
        warn_once("image_layers.shader", "Could not build the layer shader", exc)
    return _GPU["shader"]


def _white():
    if _GPU["white"] is None:
        _GPU["white"] = gpu.types.GPUTexture((1, 1), format="RGBA8", data=gpu.types.Buffer("FLOAT", 4, [1.0] * 4))
    return _GPU["white"]


def _encoding(image, texture):
    if editing.encoding(image) == "DATA":
        return 1
    return 2 if str(texture.format) in {"SRGB8_A8", "RGBA16F", "RGBA32F"} else 1


def _offscreens(size, slot):
    """Two merge buffers of ``size`` for ``slot``."""
    entry = _GPU["offscreens"].get(slot)
    if entry is None or entry[0] != size:
        if entry is not None:
            for offscreen in entry[1]:
                offscreen.free()
        entry = (size, (
            gpu.types.GPUOffScreen(size[0], size[1], format="RGBA32F"),
            gpu.types.GPUOffScreen(size[0], size[1], format="RGBA32F"),
        ))
        _GPU["offscreens"][slot] = entry
    return entry[1]


def lock_texture(lock):
    texture = _GPU["locks"].get(lock.key)
    if texture is None or texture[0] is not lock:
        height, width = lock.array.shape
        data = gpu.types.Buffer("FLOAT", width * height, np.ascontiguousarray(lock.array, dtype=np.float32).ravel())
        texture = (lock, gpu.types.GPUTexture((width, height), format="R32F", data=data))
        _GPU["locks"][lock.key] = texture
    return texture[1]


def forget_lock(key):
    _GPU["locks"].pop(key, None)


def forget_all_locks():
    """Drop every Lock Alpha texture (a new file has none of their images)."""
    _GPU["locks"].clear()


def _fullscreen_batch(program):
    # Not cached: a batch made in one GPU context (a timer) draws nothing in
    # another (the editor's draw callback).
    return batch_for_shader(
        program, "TRI_FAN", {"pos": ((-1, -1), (1, -1), (1, 1), (-1, 1)), "texCoord": ((0, 0), (1, 0), (1, 1), (0, 1))},
    )


def gpu_composite(document, lock_alpha=None, slot="main"):
    """The composite as a GPU texture (premultiplied, display encoded), or None."""
    program = shader()
    if program is None:
        return None
    size = (int(document.size[0]), int(document.size[1]))
    steps = plan(document, lock_alpha)
    first, second = _offscreens(size, slot)
    groups = _offscreens(size, slot + ".group") if any(isinstance(step, GroupStep) for step in steps) else None
    with no_depth():
        return _merge_passes(steps, program, first, second, groups)


class no_depth:
    """The Image Editor draws with a depth test on, and the merge buffers have
    a depth buffer: without turning it off a pass drawn from a draw callback
    is lost."""

    def __enter__(self):
        self.test = gpu.state.depth_test_get()
        self.mask = gpu.state.depth_mask_get()
        gpu.state.depth_test_set("NONE")
        gpu.state.depth_mask_set(False)
        return self

    def __exit__(self, *_args):
        gpu.state.depth_test_set(self.test)
        gpu.state.depth_mask_set(self.mask)
        return False


def _merge_passes(steps, program, first, second, group_buffers):
    batch = _fullscreen_batch(program)
    white = _white()
    identity = Matrix.Identity(4)
    with first.bind():
        gpu.state.active_framebuffer_get().clear(color=(0.0, 0.0, 0.0, 0.0))
    read, write = first, second
    for step in steps:
        flags = 0
        mask = base = base_mask = lock = white
        base_encoding = 1
        if isinstance(step, GroupStep):
            source = _merge_passes(step.steps, program, group_buffers[0], group_buffers[1], None)
            flags |= 16
            src_encoding = 1
        else:
            source = gpu.texture.from_image(step.image)
            src_encoding = _encoding(step.image, source)
            if step.mask is not None:
                flags |= 1
                mask = gpu.texture.from_image(step.mask)
            if step.base is not None:
                flags |= 2
                base = gpu.texture.from_image(step.base)
                base_encoding = _encoding(step.base, base)
                if step.base_mask is not None:
                    flags |= 8
                    base_mask = gpu.texture.from_image(step.base_mask)
            if step.lock is not None:
                flags |= 4
                lock = lock_texture(step.lock)
        with write.bind():
            with gpu.matrix.push_pop(), gpu.matrix.push_pop_projection():
                gpu.matrix.load_identity()
                gpu.matrix.load_projection_matrix(identity)
                gpu.state.blend_set("NONE")
                program.bind()
                _uniform_float(program, "mvp", identity)
                _uniform_int(program, "pass_kind", 2)
                _uniform_int(program, "blend", BLEND_INDEX.get(step.layer.blend_mode, 0))
                _uniform_int(program, "flags", flags)
                _uniform_int(program, "src_encoding", src_encoding)
                _uniform_int(program, "base_encoding", base_encoding)
                _uniform_float(program, "opacity", float(step.layer.opacity))
                _uniform_sampler(program, "dst", read.texture_color)
                _uniform_sampler(program, "src", source)
                _uniform_sampler(program, "mask", mask)
                _uniform_sampler(program, "base", base)
                _uniform_sampler(program, "base_mask", base_mask)
                _uniform_sampler(program, "lock_alpha", lock)
                batch.draw(program)
        read, write = write, read
    return read.texture_color


def read_texture(texture):
    return np.array(texture.read(), dtype=np.float32)


def draw_composite(texture, corners):
    """Checkerboard, then the composite, on the region quad ``corners``."""
    program = shader()
    if program is None or texture is None:
        return
    batch = batch_for_shader(program, "TRI_FAN", {"pos": corners, "texCoord": ((0, 0), (1, 0), (1, 1), (0, 1))})
    mvp = gpu.matrix.get_projection_matrix() @ gpu.matrix.get_model_view_matrix()
    white = _white()
    program.bind()
    _uniform_float(program, "mvp", mvp)
    for name in ("src", "mask", "base", "base_mask", "lock_alpha"):
        _uniform_sampler(program, name, white)
    _uniform_sampler(program, "dst", texture)
    _uniform_int(program, "pass_kind", 0)
    gpu.state.blend_set("NONE")
    batch.draw(program)
    _uniform_int(program, "pass_kind", 3)
    gpu.state.blend_set("ALPHA_PREMULT")
    batch.draw(program)
    gpu.state.blend_set("NONE")


def thumbnail_pixels(texture, size, longest):
    """Straight RGBA (h, w, 4) of a premultiplied composite ``texture``,
    scaled down to ``longest`` pixels."""
    width, height = size
    scale = min(1.0, float(longest) / max(width, height, 1))
    tw, th = max(1, int(round(width * scale))), max(1, int(round(height * scale)))
    program = shader()
    offscreen = gpu.types.GPUOffScreen(tw, th, format="RGBA32F")
    try:
        white = _white()
        identity = Matrix.Identity(4)
        with offscreen.bind(), no_depth():
            gpu.state.active_framebuffer_get().clear(color=(0.0, 0.0, 0.0, 0.0))
            with gpu.matrix.push_pop(), gpu.matrix.push_pop_projection():
                gpu.matrix.load_identity()
                gpu.matrix.load_projection_matrix(identity)
                program.bind()
                _uniform_float(program, "mvp", identity)
                for name in ("src", "mask", "base", "base_mask", "lock_alpha"):
                    _uniform_sampler(program, name, white)
                _uniform_sampler(program, "dst", texture)
                _uniform_int(program, "pass_kind", 1)
                gpu.state.blend_set("NONE")
                _fullscreen_batch(program).draw(program)
        pixels = read_texture(offscreen.texture_color)
    finally:
        offscreen.free()
    alpha = pixels[..., 3:4]
    pixels[..., :3] = np.where(alpha > 1.0e-6, pixels[..., :3] / np.where(alpha > 1.0e-6, alpha, 1.0), 0.0)
    return np.clip(pixels, 0.0, 1.0)


def image_thumbnail(image, longest):
    """Straight display RGBA of one image, scaled down on the GPU."""
    program = shader()
    width, height = (int(v) for v in image.size)
    scale = min(1.0, float(longest) / max(width, height, 1))
    tw, th = max(1, int(round(width * scale))), max(1, int(round(height * scale)))
    offscreen = gpu.types.GPUOffScreen(tw, th, format="RGBA32F")
    try:
        white = _white()
        identity = Matrix.Identity(4)
        source = gpu.texture.from_image(image)
        with offscreen.bind(), no_depth():
            gpu.state.active_framebuffer_get().clear(color=(0.0, 0.0, 0.0, 0.0))
            with gpu.matrix.push_pop(), gpu.matrix.push_pop_projection():
                gpu.matrix.load_identity()
                gpu.matrix.load_projection_matrix(identity)
                program.bind()
                _uniform_float(program, "mvp", identity)
                for name in ("dst", "mask", "base", "base_mask", "lock_alpha"):
                    _uniform_sampler(program, name, white)
                # A Normal merge over nothing gives the layer itself, premultiplied.
                with first_pass_target() as empty:
                    _uniform_sampler(program, "dst", empty)
                _uniform_sampler(program, "src", source)
                _uniform_int(program, "pass_kind", 2)
                _uniform_int(program, "blend", 0)
                _uniform_int(program, "flags", 0)
                _uniform_int(program, "src_encoding", _encoding(image, source))
                _uniform_int(program, "base_encoding", 1)
                _uniform_float(program, "opacity", 1.0)
                gpu.state.blend_set("NONE")
                _fullscreen_batch(program).draw(program)
        pixels = read_texture(offscreen.texture_color)
    finally:
        offscreen.free()
    alpha = pixels[..., 3:4]
    pixels[..., :3] = np.where(alpha > 1.0e-6, pixels[..., :3] / np.where(alpha > 1.0e-6, alpha, 1.0), 0.0)
    return np.clip(pixels, 0.0, 1.0)


class first_pass_target:
    """A 1x1 transparent texture, as the "nothing below" of a merge."""

    _texture = None

    def __enter__(self):
        if first_pass_target._texture is None:
            first_pass_target._texture = gpu.types.GPUTexture(
                (1, 1), format="RGBA32F", data=gpu.types.Buffer("FLOAT", 4, [0.0] * 4),
            )
        return first_pass_target._texture

    def __exit__(self, *_args):
        return False


# -- importing images ------------------------------------------------------------------

PLACEMENTS = (
    ("FIT", "Fit", "Scale the image to fit inside, keeping its proportions"),
    ("FILL", "Fill", "Scale the image to cover everything, keeping its proportions (the edges are cut)"),
    ("STRETCH", "Stretch", "Scale the image to the size of the document"),
    ("CENTER", "Original Size", "Keep the image's size, in the center"),
)


def resize_straight(straight, width, height):
    """Bilinear resize of straight pixels (merged premultiplied, so the edges of
    transparent areas do not darken)."""
    source_height, source_width = straight.shape[:2]
    if (source_width, source_height) == (width, height):
        return np.array(straight, copy=True)
    work = np.array(straight, dtype=np.float32, copy=True)
    work[..., :3] *= work[..., 3:4]

    def axis(target, source):
        positions = np.clip((np.arange(target, dtype=np.float32) + 0.5) * (source / target) - 0.5, 0.0, source - 1)
        low = np.floor(positions).astype(np.int64)
        high = np.minimum(low + 1, source - 1)
        return low, high, (positions - low).astype(np.float32)

    if width < source_width or height < source_height:
        # Shrinking a lot: average blocks first, so details do not alias.
        step_x = max(1, source_width // max(1, width))
        step_y = max(1, source_height // max(1, height))
        if step_x > 1 or step_y > 1:
            cut_h = (source_height // step_y) * step_y
            cut_w = (source_width // step_x) * step_x
            work = work[:cut_h, :cut_w].reshape(cut_h // step_y, step_y, cut_w // step_x, step_x, 4).mean(axis=(1, 3))
            source_height, source_width = work.shape[:2]
    y0, y1, fy = axis(height, source_height)
    x0, x1, fx = axis(width, source_width)
    top = work[y0][:, x0] * (1.0 - fx)[None, :, None] + work[y0][:, x1] * fx[None, :, None]
    bottom = work[y1][:, x0] * (1.0 - fx)[None, :, None] + work[y1][:, x1] * fx[None, :, None]
    result = top * (1.0 - fy)[:, None, None] + bottom * fy[:, None, None]
    alpha = result[..., 3:4]
    result[..., :3] = np.where(alpha > 1.0e-6, result[..., :3] / np.where(alpha > 1.0e-6, alpha, 1.0), 0.0)
    return result


def place_image(straight, size, placement="FIT"):
    """``straight`` pixels placed on a transparent image of ``size``."""
    width, height = int(size[0]), int(size[1])
    source_height, source_width = straight.shape[:2]
    if placement == "STRETCH":
        target = (width, height)
    else:
        if placement == "FIT":
            scale = min(width / source_width, height / source_height)
        elif placement == "FILL":
            scale = max(width / source_width, height / source_height)
        else:
            scale = 1.0
        target = (max(1, round(source_width * scale)), max(1, round(source_height * scale)))
    pixels = resize_straight(straight, *target)
    result = np.zeros((height, width, 4), dtype=np.float32)
    left = (width - target[0]) // 2
    bottom = (height - target[1]) // 2
    x0, y0 = max(0, left), max(0, bottom)
    x1, y1 = min(width, left + target[0]), min(height, bottom + target[1])
    if x1 > x0 and y1 > y0:
        result[y0:y1, x0:x1] = pixels[y0 - bottom:y1 - bottom, x0 - left:x1 - left]
    return result


# -- text layers ------------------------------------------------------------------------

_FONTS = {}


def font_id(path):
    """blf font for ``path`` (a font file), Blender's own font when empty or unreadable."""
    path = str(path or "")
    if not path:
        return 0
    if path not in _FONTS:
        try:
            import bpy

            loaded = blf.load(bpy.path.abspath(path))
        except (OSError, RuntimeError, ValueError):
            loaded = -1
        _FONTS[path] = loaded if loaded is not None and loaded >= 0 else 0
    return _FONTS[path]


def text_lines(text):
    """Lines of a text layer: "\\n" typed in the text field starts a new line."""
    return str(text or "").replace("\\n", "\n").split("\n")


def render_text(size, text, *, font_path="", text_size=48, color=(0.0, 0.0, 0.0, 1.0),
                center=(0.5, 0.5), align="CENTER", line_spacing=1.2):
    """``text`` drawn with blf on a transparent image of ``size``: premultiplied,
    display encoded, as a NumPy array (h, w, 4)."""
    width, height = int(size[0]), int(size[1])
    font = font_id(font_path)
    lines = text_lines(text)
    pixel_size = max(1.0, float(text_size))
    blf.size(font, pixel_size)
    widths = [blf.dimensions(font, line)[0] for line in lines]
    block_width = max(widths, default=0.0)
    step = pixel_size * float(line_spacing)
    block_height = pixel_size + step * (len(lines) - 1)
    left = float(center[0]) * width - block_width / 2.0
    top = float(center[1]) * height + block_height / 2.0
    projection = Matrix.Identity(4)
    projection[0][0] = 2.0 / width
    projection[1][1] = 2.0 / height
    projection[0][3] = -1.0
    projection[1][3] = -1.0
    offscreen = gpu.types.GPUOffScreen(width, height, format="RGBA32F")
    try:
        with offscreen.bind(), no_depth():
            gpu.state.active_framebuffer_get().clear(color=(0.0, 0.0, 0.0, 0.0))
            with gpu.matrix.push_pop(), gpu.matrix.push_pop_projection():
                gpu.matrix.load_identity()
                gpu.matrix.load_projection_matrix(projection)
                gpu.state.blend_set("ALPHA")
                blf.color(font, float(color[0]), float(color[1]), float(color[2]), float(color[3]))
                for number, (line, line_width) in enumerate(zip(lines, widths)):
                    if align == "LEFT":
                        x = left
                    elif align == "RIGHT":
                        x = left + block_width - line_width
                    else:
                        x = left + (block_width - line_width) / 2.0
                    # The baseline sits about 0.78 of the size under the top of a line.
                    y = top - number * step - pixel_size * 0.78
                    blf.position(font, round(x), round(y), 0.0)
                    blf.draw(font, line)
                gpu.state.blend_set("NONE")
        pixels = read_texture(offscreen.texture_color)
    finally:
        offscreen.free()
    return np.clip(pixels.reshape(height, width, 4), 0.0, 1.0)


def free():
    for path, font in list(_FONTS.items()):
        if font:
            try:
                import bpy

                blf.unload(bpy.path.abspath(path))
            except (RuntimeError, ValueError):
                pass
    _FONTS.clear()
    for _size, pair in _GPU["offscreens"].values():
        for offscreen in pair:
            try:
                offscreen.free()
            except Exception:  # noqa: BLE001 - freeing at shutdown
                pass
    _GPU["offscreens"].clear()
    _GPU["locks"].clear()
    _GPU["shader"] = None
    _GPU["failed"] = False
    _GPU["white"] = None
    first_pass_target._texture = None
