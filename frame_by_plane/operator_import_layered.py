"""Layered and exchange imports: Toon Boom export, PSD, Procreate, the layered import report and their file handlers.

Moved out of operator_import.py unchanged. operator_import re-exports these
names for existing callers and reloads this module with itself.
"""

import os

import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty
from bpy.types import Operator

from .operator_import import (
    FBPTransaction,
    FBP_DATA_IO_ERRORS,
    FBP_LAYERED_EXTENSIONS,
    _FBP_FOLDER_PREVIEW_LIMIT,
    _FBP_TOON_BOOM_CONFIRM_TIMELINE_FRAMES,
    _FBP_TOON_BOOM_WARNING_TIMELINE_FRAMES,
    _fbp_clear_layered_import_report,
    _fbp_color_tag_for_group,
    _fbp_discard_folder_scan_cache,
    _fbp_draw_import_alpha_crop_options,
    _fbp_folder_import_size_flags,
    _fbp_folder_rows_preview_text,
    _fbp_folder_rows_summary,
    _fbp_folder_rows_token,
    _fbp_pending_snapshot,
    _fbp_refresh_pending_tree,
    _fbp_require_import_scene_properties,
    _fbp_resolve_selected_folder,
    _fbp_restore_pending_snapshots,
    _fbp_scan_folder_rows_cached,
    _fbp_scene_import_directory,
    _fbp_store_layered_import_report,
    _fbp_view3d_file_drop_poll,
    clean_layer_name_from_path,
    configure_layout,
    fbp_default_procreate_cache_root,
    fbp_default_psd_cache_root,
    fbp_extract_procreate_layers,
    fbp_extract_psd_layers,
    fbp_feature_enabled,
    fbp_icon,
    fbp_inspect_procreate_layers,
    fbp_inspect_psd_layers,
    fbp_layered_backend_status,
    fbp_media_cache_roots,
    fbp_order_sequence_files,
    fbp_probe_layered_document,
    fbp_sequence_exposure_durations,
    fbp_warn,
)


def fbp_toon_boom_exchange_capabilities():
    """Return the verified Toon Boom exchange scope as primitive diagnostics."""
    return {
        "raster_export_folder": True,
        "numbered_exposure_gaps": True,
        "native_xstage_import": False,
        "vector_to_grease_pencil": False,
        "palette_nodes": False,
        "peg_hierarchy": False,
        "drawing_substitutions": False,
        "round_trip_export": False,
    }


def _fbp_count_toon_boom_project_files(root):
    """Count native Harmony project files without opening proprietary data."""
    if not root or not os.path.isdir(root):
        return 0
    count = 0
    try:
        for directory, _folders, files in os.walk(root):
            count += sum(1 for name in files if str(name).lower().endswith(".xstage"))
            if count >= 1000:
                break
    except OSError:
        return 0
    return count


def _fbp_prepare_toon_boom_pending_rows(context, base, rows, *, preserve_exposure_gaps=True):
    """Populate Multiplane Setup from a Toon Boom Harmony image export."""
    scene = context.scene
    _fbp_clear_layered_import_report(scene)
    scene.fbp_creation_mode = 'MULTI'
    scene.fbp_parent_import_path = base
    scene.fbp_project_path = base
    scene.fbp_last_directory = base
    scene.fbp_pending_planes.clear()

    color_map = {}
    total_exposure_frames = 0
    preserved_hold_frames = 0
    timed_sequences = 0
    for name, collection_name, directory, files, follow_collection_color in rows:
        ordered_files = fbp_order_sequence_files(files, reverse=False)
        if not ordered_files:
            continue
        durations, frame_numbers = fbp_sequence_exposure_durations(
            ordered_files,
            clean_layer_name_from_path(directory),
            preserve_gaps=bool(preserve_exposure_gaps),
        )
        if len(frame_numbers) == len(ordered_files):
            timed_sequences += 1
        if len(durations) != len(ordered_files):
            durations = [1] * len(ordered_files)
        total_exposure_frames += sum(durations)
        preserved_hold_frames += sum(max(0, value - 1) for value in durations)

        item = scene.fbp_pending_planes.add()
        item.name = name
        item.collection_name = collection_name
        item.directory = directory
        item.files_str = '|'.join(ordered_files)
        item.follow_collection_color = bool(follow_collection_color)
        item.source_preset = 'TOON_BOOM_EXPORT'
        item.source_frame_numbers_str = '|'.join(str(value) for value in frame_numbers)
        item.source_durations_str = '|'.join(str(value) for value in durations)
        color_key = (
            collection_name
            if item.follow_collection_color and collection_name
            else f"{os.path.normcase(os.path.abspath(directory or base))}::{name}"
        )
        item.fbp_color_tag = _fbp_color_tag_for_group(color_key, color_map)

    scene.fbp_pending_open_collections = ''
    _fbp_refresh_pending_tree(context)
    return {
        'layers': len(scene.fbp_pending_planes),
        'timed_sequences': timed_sequences,
        'exposure_frames': total_exposure_frames,
        'hold_frames': preserved_hold_frames,
    }


class FBP_OT_ImportToonBoomExport(Operator):
    bl_idname = 'fbp.import_toon_boom_export'
    bl_label = 'Import Toon Boom Export'
    bl_description = (
        'Read a Toon Boom Harmony image export as collapsed Multiplane Setup collections, '
        'group numbered raster drawings into sequences and optionally preserve exposure gaps; native .xstage projects are not parsed'
    )
    bl_options = {'REGISTER', 'UNDO'}

    filter_folder: BoolProperty(description='Toggle this option for the current import workflow. Disabled keeps the data available but prevents this behavior from being applied.', default=True, options={'HIDDEN', 'SKIP_SAVE'})
    directory: StringProperty(
        name='Export Folder',
        description='Root folder containing Toon Boom Harmony PNG/image sequences',
        subtype='DIR_PATH',
        options={'SKIP_SAVE'},
    )
    preflight_ready: BoolProperty(description='Toggle this option for the current import workflow. Disabled keeps the data available but prevents this behavior from being applied.', default=False, options={'HIDDEN', 'SKIP_SAVE'})
    preserve_exposure_gaps: BoolProperty(
        name='Preserve Numbered Exposure Gaps',
        description=(
            'Use gaps between drawing numbers as hold durations: for example Drawing_0001 and '
            'Drawing_0004 keep the first drawing visible for three timeline frames'
        ),
        default=True,
        options={'SKIP_SAVE'},
    )
    detected_layers: IntProperty(description='Detected Layers value used by the current import workflow. Changes are applied only to compatible Frame By Plane data.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_files: IntProperty(description='Filesystem path used by this command. Source media stays external unless an operation explicitly packs or renames it.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_collections: IntProperty(description='Collection identifier or path used to target a Frame By Plane layer group without relying on visible display order.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_sequences: IntProperty(description='Detected Sequences value used by the current import workflow. Changes are applied only to compatible Frame By Plane data.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_exposure_frames: IntProperty(description='Timeline frame or frame-count value used by the selected animation, sequence or loop operation.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_hold_frames: IntProperty(description='Timeline frame or frame-count value used by the selected animation, sequence or loop operation.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_preview: StringProperty(description='Detected Preview value used by the current import workflow. Changes are applied only to compatible Frame By Plane data.', default='', options={'HIDDEN', 'SKIP_SAVE'})
    detected_snapshot_token: StringProperty(description='Detected Snapshot Token value used by the current import workflow. Changes are applied only to compatible Frame By Plane data.', default='', options={'HIDDEN', 'SKIP_SAVE'})
    detected_gap_state: BoolProperty(description='Toggle this option for the current import workflow. Disabled keeps the data available but prevents this behavior from being applied.', default=True, options={'HIDDEN', 'SKIP_SAVE'})
    detected_xstage_files: IntProperty(
        description='Native Harmony .xstage files detected but intentionally not parsed by the raster exchange workflow.',
        default=0,
        min=0,
        options={'HIDDEN', 'SKIP_SAVE'},
    )
    allow_very_large_import: BoolProperty(
        name='Prepare This Very Large Export',
        description='Confirm preparing a very large Toon Boom export in Multiplane Setup',
        default=False,
        options={'SKIP_SAVE'},
    )

    def _base(self):
        return _fbp_resolve_selected_folder('', self.directory)

    def _size_flags(self):
        warning, confirmation = _fbp_folder_import_size_flags({
            'layers': self.detected_layers,
            'files': self.detected_files,
        })
        if self.detected_exposure_frames >= _FBP_TOON_BOOM_WARNING_TIMELINE_FRAMES:
            warning = True
        if self.detected_exposure_frames >= _FBP_TOON_BOOM_CONFIRM_TIMELINE_FRAMES:
            confirmation = True
        return warning, confirmation

    def _refresh(self, base, *, consume=False):
        rows = _fbp_scan_folder_rows_cached(base, animation=True, consume=consume)
        summary = _fbp_folder_rows_summary(rows)
        exposure_frames = 0
        hold_frames = 0
        sequence_count = 0
        for _name, _collection, directory, files, _follow in rows:
            durations, frame_numbers = fbp_sequence_exposure_durations(
                files,
                clean_layer_name_from_path(directory),
                preserve_gaps=bool(self.preserve_exposure_gaps),
            )
            if len(frame_numbers) == len(files) and len(files) > 1:
                sequence_count += 1
            exposure_frames += sum(durations)
            hold_frames += sum(max(0, value - 1) for value in durations)
        self.detected_layers = summary['layers']
        self.detected_files = summary['files']
        self.detected_collections = summary['collections']
        self.detected_sequences = sequence_count
        self.detected_exposure_frames = exposure_frames
        self.detected_hold_frames = hold_frames
        self.detected_preview = _fbp_folder_rows_preview_text(rows)
        self.detected_snapshot_token = _fbp_folder_rows_token(base, rows)
        self.detected_gap_state = bool(self.preserve_exposure_gaps)
        self.detected_xstage_files = _fbp_count_toon_boom_project_files(base)
        return rows

    def _open_preflight(self, context, base):
        if not base or not os.path.isdir(base):
            self.report({'WARNING'}, 'Choose a valid Toon Boom export folder')
            return {'CANCELLED'}
        self.directory = base
        rows = self._refresh(base, consume=False)
        if not rows:
            _fbp_discard_folder_scan_cache(base)
            self.report({'WARNING'}, 'No supported image sequences or media found')
            return {'CANCELLED'}
        self.preflight_ready = True
        self.allow_very_large_import = False
        return context.window_manager.invoke_props_dialog(self, width=520)

    def invoke(self, context, event):
        if not _fbp_require_import_scene_properties(self, context.scene):
            return {'CANCELLED'}
        path = _fbp_scene_import_directory(
            context.scene, "fbp_last_directory", "fbp_project_path",
        )
        if path and os.path.isdir(bpy.path.abspath(path)):
            self.directory = path
        self.preflight_ready = False
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def check(self, context):
        if not self.preflight_ready:
            return False
        base = self._base()
        if not base or not os.path.isdir(base):
            return False
        if bool(self.detected_gap_state) == bool(self.preserve_exposure_gaps):
            return False
        previous = (self.detected_exposure_frames, self.detected_hold_frames)
        self._refresh(base, consume=False)
        self.allow_very_large_import = False
        return previous != (self.detected_exposure_frames, self.detected_hold_frames)

    def draw(self, context):
        layout = configure_layout(self.layout)
        base = self._base()
        layout.label(text='Toon Boom Harmony Export', icon=fbp_icon('EXPORT'))
        if base:
            layout.label(text=os.path.basename(os.path.normpath(base)) or base, icon=fbp_icon('FILE_FOLDER'))
        if not self.preflight_ready:
            layout.label(text='Choose the root folder produced by your Harmony export.', icon=fbp_icon('BLANK1'))
            return

        summary = layout.box()
        summary.label(
            text=f"Detected: {self.detected_layers} layer(s) from {self.detected_files} media file(s)",
            icon=fbp_icon('OUTLINER_COLLECTION'),
        )
        row = summary.row(align=False)
        row.label(text=f"Sequences: {self.detected_sequences}")
        row.label(text=f"Collections: {self.detected_collections}")
        summary.label(text=f"Prepared timeline frames: {self.detected_exposure_frames}")
        if self.detected_hold_frames:
            summary.label(text=f"Numbered gaps preserved as {self.detected_hold_frames} hold frame(s)", icon=fbp_icon('FORWARD'))

        layout.prop(self, 'preserve_exposure_gaps')
        if self.detected_preview:
            preview = layout.box()
            preview.label(text='Detected Layers', icon=fbp_icon('OUTLINER_COLLECTION'))
            for line in self.detected_preview.splitlines():
                preview.label(text=line)
            remaining = max(0, self.detected_layers - _FBP_FOLDER_PREVIEW_LIMIT)
            if remaining:
                preview.label(text=f"… and {remaining} more layer(s)", icon=fbp_icon('DOT'))

        warning, confirmation = self._size_flags()
        if warning:
            box = layout.box()
            box.alert = True
            box.label(text='Large Toon Boom export', icon=fbp_icon('ERROR'))
            box.label(text='The setup may contain many layers, linked images or timeline frames.')
            if self.detected_exposure_frames >= _FBP_TOON_BOOM_WARNING_TIMELINE_FRAMES:
                box.label(text=f"Prepared timeline length: {self.detected_exposure_frames} frames")
            if confirmation:
                box.prop(self, 'allow_very_large_import')

        footer = layout.box()
        footer.label(text='The export is sent to Multiplane Setup before generation.', icon=fbp_icon('BLANK1'))
        footer.label(text='PNG alpha is preserved; unsupported and technical-map files are ignored.')
        footer.label(text='Collections start collapsed for faster review.')
        if self.detected_xstage_files:
            warning = layout.box()
            warning.alert = True
            warning.label(
                text=f"{self.detected_xstage_files} native .xstage project file(s) detected",
                icon=fbp_icon('INFO'),
            )
            warning.label(text='Frame By Plane imports the exported raster drawings only.')
            warning.label(text='Vectors, palettes, pegs and drawing substitutions are not parsed.')

    def cancel(self, context):
        base = self._base()
        if base:
            _fbp_discard_folder_scan_cache(base)

    def execute(self, context):
        base = self._base()
        if not base or not os.path.isdir(base):
            self.report({'WARNING'}, 'Choose a valid Toon Boom export folder')
            return {'CANCELLED'}
        if not self.preflight_ready:
            return self._open_preflight(context, base)

        confirmed_token = self.detected_snapshot_token
        rows = self._refresh(base, consume=True)
        if not rows:
            self.report({'WARNING'}, 'No supported image sequences or media found')
            return {'CANCELLED'}
        if confirmed_token and self.detected_snapshot_token != confirmed_token:
            self.allow_very_large_import = False
            self.report({'ERROR'}, 'Export sources changed after preview; review the import again')
            return {'CANCELLED'}

        _warning, confirmation = self._size_flags()
        if confirmation and not self.allow_very_large_import:
            self.report({'ERROR'}, 'Confirm the very large export before continuing')
            return {'CANCELLED'}

        stats = _fbp_prepare_toon_boom_pending_rows(
            context,
            base,
            rows,
            preserve_exposure_gaps=bool(self.preserve_exposure_gaps),
        )
        if not stats['layers']:
            self.report({'WARNING'}, 'No Toon Boom layers could be prepared')
            return {'CANCELLED'}
        self.report(
            {'INFO'},
            f"Toon Boom: {stats['layers']} layer(s) sent to Multiplane Setup; "
            f"{stats['hold_frames']} hold frame(s) preserved",
        )
        return {'FINISHED'}


def _fbp_layered_cache_root(context, source_path):
    """Prefer the project's assets folder, then beside the source, then user data."""
    extension = os.path.splitext(str(source_path or ""))[1].lower()
    beside_source = (
        fbp_default_procreate_cache_root(source_path)
        if extension == '.procreate'
        else fbp_default_psd_cache_root(source_path)
    )
    for root in fbp_media_cache_roots('layers', beside_source):
        try:
            os.makedirs(root, exist_ok=True)
            return root
        except OSError:
            continue
    raise OSError("No writable persistent folder is available for extracted layered-document images")


def _fbp_layered_report_snapshot(scene):
    """Capture scene-level layered import diagnostics as primitive values."""
    names = (
        'fbp_layered_report_source',
        'fbp_layered_report_format',
        'fbp_layered_report_backend',
        'fbp_layered_report_cache_reused',
        'fbp_layered_report_fallback_preview',
        'fbp_layered_report_skipped_layers',
        'fbp_layered_report_flattened_groups',
        'fbp_layered_report_merged_clipping',
        'fbp_layered_report_decoded_layers',
        'fbp_layered_report_transferred_blends',
        'fbp_layered_report_transferred_masks',
        'fbp_layered_report_transferred_clipping',
        'fbp_layered_report_unsupported_blends',
        'fbp_layered_report_warnings',
    )
    return {name: getattr(scene, name, None) for name in names}


def _fbp_restore_layered_pending_state(
    context,
    pending_snapshots,
    scene_values,
    report_values,
):
    """Restore the complete Multiplane Setup state after a failed import."""
    scene = context.scene
    for name, value in dict(scene_values or {}).items():
        setattr(scene, name, value)
    _fbp_restore_pending_snapshots(scene, tuple(pending_snapshots or ()))
    for name, value in dict(report_values or {}).items():
        setattr(scene, name, value)
    _fbp_refresh_pending_tree(context)
    return True


def _fbp_prepare_layered_pending_rows(context, source_path, extraction):
    """Atomically replace Multiplane Setup rows from one layered document."""
    scene = context.scene
    records = tuple(getattr(extraction, 'records', ()) or ())
    pending_snapshots = tuple(
        _fbp_pending_snapshot(item)
        for item in tuple(getattr(scene, 'fbp_pending_planes', ()) or ())
    )
    scene_values = {
        'fbp_creation_mode': getattr(scene, 'fbp_creation_mode', 'MULTI'),
        'fbp_parent_import_path': getattr(scene, 'fbp_parent_import_path', ''),
        'fbp_project_path': getattr(scene, 'fbp_project_path', ''),
        'fbp_last_directory': getattr(scene, 'fbp_last_directory', ''),
        'fbp_pending_open_collections': getattr(scene, 'fbp_pending_open_collections', ''),
    }
    report_values = _fbp_layered_report_snapshot(scene)
    transaction = FBPTransaction(
        'Prepare layered document rows',
        kind='LAYERED_IMPORT_PREPARE',
        journal_owner=scene,
        context={
            'source_path': str(source_path or ''),
            'expected_rows': len(records),
            'previous_rows': len(pending_snapshots),
            'source_format': str(getattr(extraction, 'source_format', '') or 'LAYERED'),
        },
    )
    transaction.defer_rollback(
        _fbp_restore_layered_pending_state,
        context,
        pending_snapshots,
        scene_values,
        report_values,
        label='restore previous Multiplane Setup',
    )
    try:
        transaction.checkpoint('CLEAR_PREVIOUS_ROWS')
        scene.fbp_creation_mode = 'MULTI'
        scene.fbp_parent_import_path = source_path
        scene.fbp_project_path = os.path.dirname(source_path)
        scene.fbp_last_directory = os.path.dirname(source_path)
        scene.fbp_pending_planes.clear()
        color_map = {}
        transaction.checkpoint('POPULATE_LAYER_ROWS')
        for record in records:
            item = scene.fbp_pending_planes.add()
            item.name = record.name
            item.collection_name = record.collection_path
            item.directory = extraction.output_directory
            item.files_str = record.relative_file
            item.follow_collection_color = bool(record.collection_path)
            color_key = record.collection_path or f"{extraction.output_directory}::{record.name}"
            item.fbp_color_tag = _fbp_color_tag_for_group(color_key, color_map)
            item.source_from_layered = True
            item.source_document = source_path
            item.source_layer_path = record.source_layer_path
            item.source_layer_kind = record.kind
            item.source_layer_visible = bool(record.visible)
            item.source_layer_opacity = max(0.0, min(1.0, float(record.opacity)))
            item.source_blend_mode = record.blend_mode
            item.source_is_clipping = bool(getattr(record, 'is_clipping', False))
            mask_relative_file = str(getattr(record, 'mask_relative_file', '') or '')
            item.source_mask_file = (
                os.path.join(extraction.output_directory, mask_relative_file)
                if mask_relative_file else ''
            )
            item.source_blend_supported = bool(getattr(record, 'blend_supported', False))
            item.source_cache_key = extraction.cache_key
            item.source_preset = str(getattr(extraction, 'source_format', '') or 'LAYERED')
            item.source_flattened_group = bool(record.flattened_group)
            item.source_warnings = '\n'.join(
                str(value) for value in getattr(record, 'warnings', ()) if str(value).strip()
            )
        scene.fbp_pending_open_collections = ''
        _fbp_store_layered_import_report(scene, source_path, extraction)
        _fbp_refresh_pending_tree(context)
        actual_rows = len(scene.fbp_pending_planes)
        if actual_rows != len(records):
            raise RuntimeError(
                f'Layered setup produced {actual_rows} rows, expected {len(records)}'
            )
        if any(
            not bool(getattr(item, 'source_from_layered', False))
            or str(getattr(item, 'source_document', '') or '') != str(source_path or '')
            for item in scene.fbp_pending_planes
        ):
            raise RuntimeError('Layered setup validation failed')
        transaction.checkpoint('VALIDATED', actual_rows=actual_rows)
        transaction.commit()
        return actual_rows
    except FBP_DATA_IO_ERRORS as exc:
        transaction.rollback(reason=f'{type(exc).__name__}: {exc}')
        fbp_warn(
            'Could not prepare layered-document rows atomically',
            exc,
            event='layered_import.prepare_transaction',
            context={'source_path': str(source_path or '')},
        )
        return 0


class FBP_OT_LayeredImportReport(Operator):
    bl_idname = "fbp.layered_import_report"
    bl_label = "Layered Import Report"
    bl_description = "Inspect transferred, flattened, skipped and unsupported properties from the current PSD, PSB or Procreate setup"

    @classmethod
    def poll(cls, context):
        scene = getattr(context, 'scene', None)
        if scene is None:
            return False
        return any(
            bool(getattr(item, 'source_from_layered', False))
            for item in getattr(scene, 'fbp_pending_planes', ())
        )

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=650)

    def draw(self, context):
        scene = context.scene
        layout = configure_layout(self.layout)
        source = str(getattr(scene, 'fbp_layered_report_source', '') or '')
        source_name = os.path.basename(source) if source else 'Current Multiplane Setup'
        source_format = str(getattr(scene, 'fbp_layered_report_format', '') or 'Layered')

        header = layout.column(align=False)
        header.label(text=source_name, icon=fbp_icon('RENDERLAYERS'))
        details = header.row(align=False)
        details.label(text=f"Format: {source_format}")
        backend = str(getattr(scene, 'fbp_layered_report_backend', '') or '')
        if backend:
            details.label(text=f"Decoder: {backend}")
        details.label(
            text='Cache reused'
            if bool(getattr(scene, 'fbp_layered_report_cache_reused', False))
            else 'Fresh extraction'
        )

        layered_items = [
            item for item in getattr(scene, 'fbp_pending_planes', ())
            if bool(getattr(item, 'source_from_layered', False))
        ]
        selected_items = [item for item in layered_items if bool(getattr(item, 'is_selected', False))]
        hidden = sum(not bool(getattr(item, 'source_layer_visible', True)) for item in layered_items)
        reduced_opacity = sum(
            float(getattr(item, 'source_layer_opacity', 1.0) or 0.0) < 0.999
            for item in layered_items
        )
        editable_blends = sum(
            bool(getattr(item, 'source_blend_supported', False))
            and str(getattr(item, 'source_blend_mode', 'NORMAL') or 'NORMAL').upper()
            not in {'NORMAL', 'PASS_THROUGH'}
            for item in layered_items
        )
        flattened = sum(bool(getattr(item, 'source_flattened_group', False)) for item in layered_items)

        stats = layout.box()
        stats.label(text='Prepared Setup', icon=fbp_icon('BLANK1'))
        grid = stats.grid_flow(columns=2, even_columns=True, even_rows=False, align=False)
        grid.label(text=f"Prepared layers: {len(layered_items)}")
        grid.label(text=f"Checked layers: {len(selected_items)}")
        grid.label(text=f"Hidden layers: {hidden}")
        grid.label(text=f"Reduced opacity: {reduced_opacity}")
        grid.label(text=f"Editable blend modes: {editable_blends}")
        grid.label(text=f"Flattened groups: {flattened}")

        transfer = layout.box()
        transfer.label(text='Transferred Source Data', icon=fbp_icon('NODE_MATERIAL'))
        grid = transfer.grid_flow(columns=2, even_columns=True, even_rows=False, align=False)
        grid.label(text=f"Blend modes: {int(getattr(scene, 'fbp_layered_report_transferred_blends', 0) or 0)}")
        grid.label(text=f"Layer masks: {int(getattr(scene, 'fbp_layered_report_transferred_masks', 0) or 0)}")
        grid.label(text=f"Clipping layers: {int(getattr(scene, 'fbp_layered_report_transferred_clipping', 0) or 0)}")
        grid.label(text=f"Decoded layers: {int(getattr(scene, 'fbp_layered_report_decoded_layers', 0) or 0)}")

        compatibility = layout.box()
        compatibility.label(text='Original Extraction Compatibility', icon=fbp_icon('MOD_MASK'))
        grid = compatibility.grid_flow(columns=2, even_columns=True, even_rows=False, align=False)
        grid.label(text=f"Skipped layers: {int(getattr(scene, 'fbp_layered_report_skipped_layers', 0) or 0)}")
        grid.label(text=f"Unsupported blends: {int(getattr(scene, 'fbp_layered_report_unsupported_blends', 0) or 0)}")
        grid.label(text=f"Baked clipping: {int(getattr(scene, 'fbp_layered_report_merged_clipping', 0) or 0)}")
        grid.label(text=f"Flattened source groups: {int(getattr(scene, 'fbp_layered_report_flattened_groups', 0) or 0)}")
        if bool(getattr(scene, 'fbp_layered_report_fallback_preview', False)):
            fallback = compatibility.row(align=False)
            fallback.alert = True
            fallback.label(text='The document used a flattened preview fallback.', icon=fbp_icon('ERROR'))

        warnings = []
        document_warnings = str(getattr(scene, 'fbp_layered_report_warnings', '') or '')
        warnings.extend(line.strip() for line in document_warnings.splitlines() if line.strip())
        for item in layered_items:
            layer_path = str(
                getattr(item, 'source_layer_path', '')
                or getattr(item, 'name', '')
                or 'Layer'
            )
            for line in str(getattr(item, 'source_warnings', '') or '').splitlines():
                line = line.strip()
                if line:
                    warnings.append(f"{layer_path}: {line}")

        if warnings:
            warning_box = layout.box()
            warning_box.label(text=f"Warnings ({len(warnings)})", icon=fbp_icon('ERROR'))
            for line in warnings[:20]:
                warning_box.label(text=line[:180])
            if len(warnings) > 20:
                warning_box.label(text=f"…and {len(warnings) - 20} more warning(s)")
        else:
            ok = layout.box()
            ok.label(text='No compatibility warnings were recorded.', icon=fbp_icon('CHECKMARK'))

    def execute(self, context):
        return {'FINISHED'}


FBP_PSD_WARN_LAYERS = 256


FBP_PSD_CONFIRM_LAYERS = 1000


FBP_PSD_WARN_PIXEL_LAYERS = 500_000_000


FBP_PSD_CONFIRM_PIXEL_LAYERS = 2_000_000_000


def _fbp_layered_pixel_layer_estimate(operator):
    """Estimate full-canvas work shared by layered-document importers."""
    return (
        int(getattr(operator, 'detected_width', 0) or 0)
        * int(getattr(operator, 'detected_height', 0) or 0)
        * max(1, int(getattr(operator, 'detected_layers', 0) or 0))
    )


def _fbp_import_absolute_path(operator):
    """Resolve one File Browser path consistently for every layered importer."""
    return os.path.abspath(bpy.path.abspath(getattr(operator, 'filepath', '') or ''))


class FBP_OT_ImportPSD(Operator):
    bl_idname = "fbp.import_psd"
    bl_label = "Import PSD / PSB"
    bl_description = "Import Photoshop layers as a Frame By Plane Multiplane while preserving groups as Blender collections"
    bl_options = {'REGISTER', 'UNDO'}

    filepath: StringProperty(description='Filesystem path used by this command. Source media stays external unless an operation explicitly packs or renames it.', subtype='FILE_PATH')
    filter_glob: StringProperty(description='Filter Glob value used by the current import workflow. Changes are applied only to compatible Frame By Plane data.', default="*.psd;*.psb", options={'HIDDEN'})
    preserve_groups: BoolProperty(
        name="Preserve Groups as Collections",
        description="Convert Photoshop groups into nested Blender collections",
        default=True,
    )
    include_hidden: BoolProperty(
        name="Import Hidden Layers",
        description="Extract hidden PSD layers too and import them disabled in Blender",
        default=False,
    )
    flatten_complex_groups: BoolProperty(
        name="Flatten Complex Groups",
        description="Flatten groups with a mask, group opacity or non-pass-through blending so their appearance is not silently misrepresented",
        default=True,
    )
    reuse_cache: BoolProperty(
        name="Reuse Extracted Layers",
        description="Reuse persistent PNG layers when the PSD revision and import options have not changed",
        default=True,
    )
    import_action: EnumProperty(
        name="After Extraction",
        description="Review extracted layers in Multiplane Setup or generate the complete rig immediately",
        items=(
            ('SETUP', "Open in Multiplane Setup", "Extract layers and open them for review before generation"),
            ('GENERATE', "Generate Multiplane", "Extract layers and immediately generate the Multiplane rig"),
        ),
        default='SETUP',
    )
    preflight_ready: BoolProperty(description='Toggle this option for the current import workflow. Disabled keeps the data available but prevents this behavior from being applied.', default=False, options={'HIDDEN', 'SKIP_SAVE'})
    detected_width: IntProperty(description='Size control for the generated result. Higher values increase visual coverage and may increase viewport cost.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_height: IntProperty(description='Size control for the generated result. Higher values increase visual coverage and may increase viewport cost.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_bit_depth: IntProperty(description='Detected Bit Depth value used by the current import workflow. Changes are applied only to compatible Frame By Plane data.', default=8, min=1, options={'HIDDEN', 'SKIP_SAVE'})
    detected_layers: IntProperty(description='Detected Layers value used by the current import workflow. Changes are applied only to compatible Frame By Plane data.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_groups: IntProperty(description='Detected Groups value used by the current import workflow. Changes are applied only to compatible Frame By Plane data.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_hidden: IntProperty(description='Detected Hidden value used by the current import workflow. Changes are applied only to compatible Frame By Plane data.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_clipping: IntProperty(description='Detected Clipping value used by the current import workflow. Changes are applied only to compatible Frame By Plane data.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_masks: IntProperty(description='Detected Masks value used by the current import workflow. Changes are applied only to compatible Frame By Plane data.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_complex_groups: IntProperty(description='Detected Complex Groups value used by the current import workflow. Changes are applied only to compatible Frame By Plane data.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_blend_modes: IntProperty(description='Detected blend modes (internal)', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    backend_version: StringProperty(description='Importer version (internal)', default="", options={'HIDDEN', 'SKIP_SAVE'})
    confirm_large_import: BoolProperty(
        name="I Understand — Continue Import",
        description="Confirm extraction of a very large PSD/PSB that may require substantial time, memory and cache storage",
        default=False,
        options={'SKIP_SAVE'},
    )

    def _is_large_document(self):
        estimate = _fbp_layered_pixel_layer_estimate(self)
        return bool(
            int(self.detected_layers) > FBP_PSD_WARN_LAYERS
            or estimate > FBP_PSD_WARN_PIXEL_LAYERS
        )

    def _requires_large_confirmation(self):
        estimate = _fbp_layered_pixel_layer_estimate(self)
        return bool(
            int(self.detected_layers) > FBP_PSD_CONFIRM_LAYERS
            or estimate > FBP_PSD_CONFIRM_PIXEL_LAYERS
        )

    def _prepare_preflight(self):
        path = _fbp_import_absolute_path(self)
        if not os.path.isfile(path) or os.path.splitext(path)[1].lower() not in {'.psd', '.psb'}:
            raise ValueError("Choose a valid PSD or PSB document")
        probe = fbp_probe_layered_document(path)
        if not probe.valid:
            raise ValueError("; ".join(probe.warnings) or "Invalid PSD/PSB document")
        status = fbp_layered_backend_status()[0]
        if not status.available:
            raise RuntimeError(status.detail)
        summary = fbp_inspect_psd_layers(path)
        self.detected_width = int(summary['width'])
        self.detected_height = int(summary['height'])
        self.detected_bit_depth = int(probe.bit_depth or 8)
        self.detected_layers = int(summary['layers'])
        self.detected_groups = int(summary['groups'])
        self.detected_hidden = int(summary['hidden_layers'])
        self.detected_clipping = int(summary['clipping_layers'])
        self.detected_masks = int(summary.get('mask_layers', 0))
        self.detected_complex_groups = int(summary['complex_groups'])
        self.detected_blend_modes = int(summary['non_normal_blend_layers'])
        self.backend_version = str(summary['backend_version'])
        self.preflight_ready = True

    def invoke(self, context, event):
        if not _fbp_require_import_scene_properties(self, context.scene):
            return {'CANCELLED'}
        path = _fbp_import_absolute_path(self)
        if path and os.path.isfile(path):
            try:
                self._prepare_preflight()
            except (OSError, ValueError, RuntimeError) as exc:
                self.report({'ERROR'}, str(exc))
                return {'CANCELLED'}
            return context.window_manager.invoke_props_dialog(self, width=560)
        start = _fbp_scene_import_directory(context.scene)
        if start:
            self.filepath = os.path.join(bpy.path.abspath(start), "")
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def draw(self, context):
        layout = configure_layout(self.layout)
        title = os.path.basename(_fbp_import_absolute_path(self)) or "PSD / PSB"
        layout.label(text=title, icon=fbp_icon('FILE'))
        info = layout.box()
        row = info.row(align=False)
        row.label(text=f"Canvas: {self.detected_width} × {self.detected_height}")
        row.label(text=f"Layers: {self.detected_layers}")
        row.label(text=f"Groups: {self.detected_groups}")
        info.label(text=f"Source depth: {self.detected_bit_depth}-bit")
        if self.detected_bit_depth > 8:
            depth_warning = info.row()
            depth_warning.alert = True
            depth_warning.label(text="Layer cache is converted to standard 8-bit RGBA PNG", icon=fbp_icon('BLANK1'))
        if self.detected_hidden:
            info.label(text=f"Hidden layers: {self.detected_hidden}", icon=fbp_icon('HIDE_ON'))
        if self.detected_clipping:
            info.label(text=f"{self.detected_clipping} clipping layer(s) will become editable Clipping Masks", icon=fbp_icon('MOD_MASK'))
        if self.detected_masks:
            info.label(text=f"{self.detected_masks} raster/vector mask(s) will become editable Imported Layer Masks", icon=fbp_icon('IMAGE_ALPHA'))
        if self.detected_complex_groups:
            info.label(text=f"{self.detected_complex_groups} complex group(s) can be flattened for safer rendering", icon=fbp_icon('BLANK1'))
        if self.detected_blend_modes:
            info.label(text=f"{self.detected_blend_modes} non-normal blend mode(s): principal modes will transfer to Layer Blend", icon=fbp_icon('NODE_MATERIAL'))
        if self._is_large_document():
            large = layout.box()
            large.alert = True
            large.label(text="Large layered document", icon=fbp_icon('ERROR'))
            large.label(text=f"Estimated full-canvas workload: {_fbp_layered_pixel_layer_estimate(self):,} layer-pixels")
            if self._requires_large_confirmation():
                large.prop(self, "confirm_large_import")
        layout.prop(self, "preserve_groups")
        layout.prop(self, "include_hidden")
        layout.prop(self, "flatten_complex_groups")
        layout.prop(self, "reuse_cache")
        _fbp_draw_import_alpha_crop_options(layout, context.scene, context)
        layout.separator()
        layout.prop(self, "import_action", expand=True)
        footer = layout.row()
        footer.enabled = False
        footer.label(text=f"PSD decoder: psd-tools {self.backend_version}")

    def execute(self, context):
        if not self.preflight_ready:
            try:
                self._prepare_preflight()
            except (OSError, ValueError, RuntimeError) as exc:
                self.report({'ERROR'}, str(exc))
                return {'CANCELLED'}
            return context.window_manager.invoke_props_dialog(self, width=560)

        if self._requires_large_confirmation() and not self.confirm_large_import:
            self.report({'WARNING'}, "Confirm the large PSD/PSB import before extraction")
            return {'CANCELLED'}

        path = _fbp_import_absolute_path(self)
        try:
            extraction = fbp_extract_psd_layers(
                path,
                cache_root=_fbp_layered_cache_root(context, path),
                preserve_groups=self.preserve_groups,
                include_hidden=self.include_hidden,
                flatten_complex_groups=self.flatten_complex_groups,
                reuse_cache=self.reuse_cache,
            )
        except (OSError, ValueError, RuntimeError) as exc:
            self.report({'ERROR'}, f"PSD import failed: {exc}")
            return {'CANCELLED'}

        prepared = _fbp_prepare_layered_pending_rows(context, path, extraction)
        if prepared <= 0:
            self.report({'WARNING'}, "The PSD did not produce any importable layers")
            return {'CANCELLED'}

        details = []
        if extraction.flattened_groups:
            details.append(f"{extraction.flattened_groups} flattened group(s)")
        if extraction.transferred_clipping_layers:
            details.append(f"{extraction.transferred_clipping_layers} clipping mask(s)")
        if extraction.transferred_masks:
            details.append(f"{extraction.transferred_masks} imported layer mask(s)")
        if extraction.transferred_blend_modes:
            details.append(f"{extraction.transferred_blend_modes} transferred blend mode(s)")
        if extraction.unsupported_blend_modes:
            details.append(f"{extraction.unsupported_blend_modes} unsupported blend mode(s)")
        if extraction.skipped_layers:
            details.append(f"{extraction.skipped_layers} skipped layer(s)")
        if extraction.time_lapse_relative_file:
            details.append("time-lapse video extracted")
        if extraction.warnings:
            details.append(f"{len(extraction.warnings)} compatibility warning(s)")
        suffix = f"; {', '.join(details)}" if details else ""
        cache_note = "reused cache" if extraction.reused_cache else "extracted PNG cache"

        if self.import_action == 'SETUP':
            context.scene.fbp_show_create_tools = True
            self.report({'INFO'}, f"PSD: {prepared} layer(s) sent to Multiplane Setup ({cache_note}){suffix}")
            return {'FINISHED'}

        self.report({'INFO'}, f"PSD: generating {prepared} layer(s) ({cache_note}){suffix}")
        return bpy.ops.fbp.generate_multiplane()


FBP_PROCREATE_WARN_LAYERS = 256


FBP_PROCREATE_CONFIRM_LAYERS = 1000


FBP_PROCREATE_WARN_PIXEL_LAYERS = 500_000_000


FBP_PROCREATE_CONFIRM_PIXEL_LAYERS = 2_000_000_000


class FBP_OT_ImportProcreate(Operator):
    bl_idname = "fbp.import_procreate"
    bl_label = "Import Procreate"
    bl_description = "Import common Procreate layer tiles as a Frame By Plane Multiplane, with a safe flattened-preview fallback"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return fbp_feature_enabled(getattr(context, 'scene', None), 'procreate_import')

    filepath: StringProperty(description='Filesystem path used by this command. Source media stays external unless an operation explicitly packs or renames it.', subtype='FILE_PATH')
    filter_glob: StringProperty(description='Filter Glob value used by the current import workflow. Changes are applied only to compatible Frame By Plane data.', default="*.procreate", options={'HIDDEN'})
    preserve_groups: BoolProperty(
        name="Preserve Groups as Collections",
        description="Convert recognized Procreate groups into nested Blender collections",
        default=True,
    )
    include_hidden: BoolProperty(
        name="Import Hidden Layers",
        description="Extract hidden Procreate layers too and import them disabled in Blender",
        default=False,
    )
    fallback_to_preview: BoolProperty(
        name="Fallback to Composite Preview",
        description="Import the embedded QuickLook preview as one plane when individual layer tiles cannot be decoded",
        default=True,
    )
    reuse_cache: BoolProperty(
        name="Reuse Extracted Layers",
        description="Reuse persistent PNG layers when the Procreate revision and import options have not changed",
        default=True,
    )
    import_action: EnumProperty(
        name="After Extraction",
        description="Review extracted layers in Multiplane Setup or generate the complete rig immediately",
        items=(
            ('SETUP', "Open in Multiplane Setup", "Extract layers and open them for review before generation"),
            ('GENERATE', "Generate Multiplane", "Extract layers and immediately generate the Multiplane rig"),
        ),
        default='SETUP',
    )
    preflight_ready: BoolProperty(description='Toggle this option for the current import workflow. Disabled keeps the data available but prevents this behavior from being applied.', default=False, options={'HIDDEN', 'SKIP_SAVE'})
    detected_width: IntProperty(description='Size control for the generated result. Higher values increase visual coverage and may increase viewport cost.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_height: IntProperty(description='Size control for the generated result. Higher values increase visual coverage and may increase viewport cost.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_layers: IntProperty(description='Detected Layers value used by the current import workflow. Changes are applied only to compatible Frame By Plane data.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_groups: IntProperty(description='Detected Groups value used by the current import workflow. Changes are applied only to compatible Frame By Plane data.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_hidden: IntProperty(description='Detected Hidden value used by the current import workflow. Changes are applied only to compatible Frame By Plane data.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_clipping: IntProperty(description='Detected Clipping value used by the current import workflow. Changes are applied only to compatible Frame By Plane data.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_masks: IntProperty(description='Detected Masks value used by the current import workflow. Changes are applied only to compatible Frame By Plane data.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_blend_modes: IntProperty(description='Detected blend modes (internal)', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_candidates: IntProperty(description='Detected Candidates value used by the current import workflow. Changes are applied only to compatible Frame By Plane data.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_entries: IntProperty(description='Detected Entries value used by the current import workflow. Changes are applied only to compatible Frame By Plane data.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    detected_has_preview: BoolProperty(description='Toggle this option for the current import workflow. Disabled keeps the data available but prevents this behavior from being applied.', default=False, options={'HIDDEN', 'SKIP_SAVE'})
    detected_video: BoolProperty(description='Toggle this option for the current import workflow. Disabled keeps the data available but prevents this behavior from being applied.', default=False, options={'HIDDEN', 'SKIP_SAVE'})
    detected_video_members: IntProperty(description='Complete embedded movie files detected in the Procreate archive.', default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    extract_time_lapse: BoolProperty(name='Extract Time-lapse Video', description='Extract one complete embedded movie into the non-destructive Procreate cache when available', default=False, options={'SKIP_SAVE'})
    backend_version: StringProperty(description='Importer version (internal)', default="", options={'HIDDEN', 'SKIP_SAVE'})
    confirm_large_import: BoolProperty(
        name="I Understand — Continue Import",
        description="Confirm extraction of a very large Procreate document that may require substantial time, memory and cache storage",
        default=False,
        options={'SKIP_SAVE'},
    )

    def _is_large_document(self):
        estimate = _fbp_layered_pixel_layer_estimate(self)
        return bool(
            int(self.detected_layers) > FBP_PROCREATE_WARN_LAYERS
            or estimate > FBP_PROCREATE_WARN_PIXEL_LAYERS
        )

    def _requires_large_confirmation(self):
        estimate = _fbp_layered_pixel_layer_estimate(self)
        return bool(
            int(self.detected_layers) > FBP_PROCREATE_CONFIRM_LAYERS
            or estimate > FBP_PROCREATE_CONFIRM_PIXEL_LAYERS
        )

    def _prepare_preflight(self):
        path = _fbp_import_absolute_path(self)
        if not os.path.isfile(path) or os.path.splitext(path)[1].lower() != '.procreate':
            raise ValueError("Choose a valid .procreate document")
        probe = fbp_probe_layered_document(path)
        if not probe.valid or probe.format != 'PROCREATE':
            raise ValueError("; ".join(probe.warnings) or "Invalid Procreate document")
        status = next(
            (item for item in fbp_layered_backend_status() if item.format == 'PROCREATE'),
            None,
        )
        if status is None or not status.available:
            raise RuntimeError(status.detail if status is not None else "Procreate decoder is unavailable")
        summary = fbp_inspect_procreate_layers(path)
        self.detected_width = int(summary['width'])
        self.detected_height = int(summary['height'])
        self.detected_layers = int(summary['layers'])
        self.detected_groups = int(summary['groups'])
        self.detected_hidden = int(summary['hidden_layers'])
        self.detected_clipping = int(summary.get('clipping_layers', 0))
        self.detected_masks = int(summary.get('mask_layers', 0))
        self.detected_blend_modes = int(summary['non_normal_blend_layers'])
        self.detected_candidates = int(summary['decodable_layer_candidates'])
        self.detected_entries = int(summary['archive_entries'])
        self.detected_has_preview = bool(summary['has_preview'])
        self.detected_video = bool(summary['video_enabled'])
        self.detected_video_members = int(summary.get('video_members', 0))
        self.extract_time_lapse = bool(self.extract_time_lapse and self.detected_video_members == 1)
        self.backend_version = str(summary['backend_version'])
        self.preflight_ready = True

    def invoke(self, context, event):
        if not _fbp_require_import_scene_properties(self, context.scene):
            return {'CANCELLED'}
        if not fbp_feature_enabled(getattr(context, 'scene', None), 'procreate_import'):
            self.report({'WARNING'}, "Enable Procreate Preview in Frame By Plane Preferences")
            return {'CANCELLED'}
        path = _fbp_import_absolute_path(self)
        if path and os.path.isfile(path):
            try:
                self._prepare_preflight()
            except (OSError, ValueError, RuntimeError) as exc:
                self.report({'ERROR'}, str(exc))
                return {'CANCELLED'}
            return context.window_manager.invoke_props_dialog(self, width=580)
        start = _fbp_scene_import_directory(context.scene)
        if start:
            self.filepath = os.path.join(bpy.path.abspath(start), "")
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def draw(self, context):
        layout = configure_layout(self.layout)
        title = os.path.basename(_fbp_import_absolute_path(self)) or "Procreate"
        layout.label(text=title, icon=fbp_icon('FILE_IMAGE'))
        info = layout.box()
        row = info.row(align=False)
        row.label(text=f"Canvas: {self.detected_width} × {self.detected_height}")
        row.label(text=f"Layers: {self.detected_layers}")
        row.label(text=f"Groups: {self.detected_groups}")
        info.label(text=f"Tile-backed layer candidates: {self.detected_candidates}")
        info.label(text=f"Archive entries: {self.detected_entries:,}")
        if self.detected_hidden:
            info.label(text=f"Hidden layers: {self.detected_hidden}", icon=fbp_icon('HIDE_ON'))
        if self.detected_clipping:
            info.label(text=f"{self.detected_clipping} clipping layer(s) will become editable Clipping Masks", icon=fbp_icon('MOD_MASK'))
        if self.detected_masks:
            info.label(text=f"{self.detected_masks} Layer Mask(s) will become editable Imported Layer Masks", icon=fbp_icon('IMAGE_ALPHA'))
        if self.detected_blend_modes:
            info.label(text=f"{self.detected_blend_modes} non-normal blend mode(s): principal modes will transfer to Layer Blend", icon=fbp_icon('NODE_MATERIAL'))
        if self.detected_video:
            if self.detected_video_members == 1:
                info.prop(self, "extract_time_lapse")
                info.label(text="A complete embedded movie can be copied to the Procreate cache", icon=fbp_icon('FILE_MOVIE'))
            else:
                info.label(text="Time-lapse data is present but uses an unsupported or ambiguous archive layout", icon=fbp_icon('BLANK1'))
        if not self.detected_candidates:
            fallback = info.row()
            fallback.alert = True
            if self.detected_has_preview:
                fallback.label(text="No decodable layer tile folders detected; the QuickLook preview can be used", icon=fbp_icon('BLANK1'))
            else:
                fallback.label(text="No decodable layer tiles or QuickLook preview detected", icon=fbp_icon('ERROR'))
        notice = layout.box()
        preview = notice.row(align=True)
        preview.alert = True
        preview.label(text="Procreate Import · Preview", icon=fbp_icon('INFO'))
        preview.operator("fbp.copy_preview_diagnostics", text="Copy Diagnostics", icon="COPYDOWN")
        notice.label(text="Outside the Frame By Plane 9 LTS stability promise.")
        notice.label(text="Review the extracted hierarchy in Multiplane Setup before generation.")
        if self._is_large_document():
            large = layout.box()
            large.alert = True
            large.label(text="Large layered document", icon=fbp_icon('ERROR'))
            large.label(text=f"Estimated full-canvas workload: {_fbp_layered_pixel_layer_estimate(self):,} layer-pixels")
            if self._requires_large_confirmation():
                large.prop(self, "confirm_large_import")
        layout.prop(self, "preserve_groups")
        layout.prop(self, "include_hidden")
        layout.prop(self, "fallback_to_preview")
        layout.prop(self, "reuse_cache")
        _fbp_draw_import_alpha_crop_options(layout, context.scene, context)
        layout.separator()
        layout.prop(self, "import_action", expand=True)
        footer = layout.row()
        footer.enabled = False
        footer.label(text=f"Local Procreate decoder: {self.backend_version}")

    def execute(self, context):
        if not fbp_feature_enabled(getattr(context, 'scene', None), 'procreate_import'):
            self.report({'WARNING'}, "Enable Procreate Preview in Frame By Plane Preferences")
            return {'CANCELLED'}
        if not self.preflight_ready:
            try:
                self._prepare_preflight()
            except (OSError, ValueError, RuntimeError) as exc:
                self.report({'ERROR'}, str(exc))
                return {'CANCELLED'}
            return context.window_manager.invoke_props_dialog(self, width=580)
        if self._requires_large_confirmation() and not self.confirm_large_import:
            self.report({'WARNING'}, "Confirm the large Procreate import before extraction")
            return {'CANCELLED'}
        path = _fbp_import_absolute_path(self)
        try:
            extraction = fbp_extract_procreate_layers(
                path,
                cache_root=_fbp_layered_cache_root(context, path),
                preserve_groups=self.preserve_groups,
                include_hidden=self.include_hidden,
                fallback_to_preview=self.fallback_to_preview,
                reuse_cache=self.reuse_cache,
                extract_time_lapse=bool(self.extract_time_lapse),
            )
        except (OSError, ValueError, RuntimeError) as exc:
            self.report({'ERROR'}, f"Procreate import failed: {exc}")
            return {'CANCELLED'}
        prepared = _fbp_prepare_layered_pending_rows(context, path, extraction)
        if prepared <= 0:
            self.report({'WARNING'}, "The Procreate document did not produce any importable layers")
            return {'CANCELLED'}
        details = []
        if extraction.fallback_preview:
            details.append("flattened QuickLook fallback")
        if extraction.transferred_clipping_layers:
            details.append(f"{extraction.transferred_clipping_layers} clipping mask(s)")
        if extraction.transferred_blend_modes:
            details.append(f"{extraction.transferred_blend_modes} transferred blend mode(s)")
        if extraction.unsupported_blend_modes:
            details.append(f"{extraction.unsupported_blend_modes} unsupported blend mode(s)")
        if extraction.skipped_layers:
            details.append(f"{extraction.skipped_layers} undecoded layer(s)")
        if extraction.warnings:
            details.append(f"{len(extraction.warnings)} compatibility warning(s)")
        suffix = f"; {', '.join(details)}" if details else ""
        cache_note = "reused cache" if extraction.reused_cache else "extracted PNG cache"
        if self.import_action == 'SETUP':
            context.scene.fbp_show_create_tools = True
            self.report({'INFO'}, f"Procreate: {prepared} layer(s) sent to Multiplane Setup ({cache_note}){suffix}")
            return {'FINISHED'}
        self.report({'INFO'}, f"Procreate: generating {prepared} layer(s) ({cache_note}){suffix}")
        return bpy.ops.fbp.generate_multiplane()


class FBP_FH_ProcreateDrop(bpy.types.FileHandler):
    bl_idname = "FBP_FH_procreate_drop"
    bl_label = "Frame By Plane Procreate"
    bl_import_operator = FBP_OT_ImportProcreate.bl_idname
    bl_file_extensions = ".procreate"

    @classmethod
    def poll_drop(cls, context):
        area = getattr(context, "area", None)
        return bool(
            area
            and area.type == 'VIEW_3D'
            and fbp_feature_enabled(getattr(context, "scene", None), "procreate_import")
        )


class FBP_FH_LayeredDrop(bpy.types.FileHandler):
    bl_idname = "FBP_FH_layered_drop"
    bl_label = "Frame By Plane PSD / PSB"
    bl_import_operator = FBP_OT_ImportPSD.bl_idname
    bl_file_extensions = ";".join(sorted(ext for ext in FBP_LAYERED_EXTENSIONS if ext in {'.psd', '.psb'}))

    poll_drop = classmethod(_fbp_view3d_file_drop_poll)
