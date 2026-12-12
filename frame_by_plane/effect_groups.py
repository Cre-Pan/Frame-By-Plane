"""Effect group records: storage keys, names, colors, collapse state and selection helpers.

Moved out of geometry_nodes.py unchanged. geometry_nodes re-exports these
names for existing callers and reloads this module with itself.
"""


from .geometry_nodes import (
    COLLECTION_COLOR_ENUM_ITEMS,
    FBP_DATA_ERRORS,
    _fbp_effect_group_owners,
    _fbp_effect_ref,
    _fbp_effect_uses_multi_instances,
    _fbp_mixed_effect_tokens,
    _fbp_normalize_effect_refs,
    assign_effect_group_id,
    effect_group_id,
    fbp_compact_idproperty_key,
    fbp_effect_definition,
    fbp_effect_instance_records_for_rig,
    fbp_normalize_effect_id,
    fbp_sync_effect_groups,
    fbp_sync_effect_items,
)


def _fbp_effect_group_storage_key(effect_id, instance_id=""):
    token = _fbp_effect_ref(effect_id, instance_id)
    if not token:
        return ""
    return fbp_compact_idproperty_key(
        f"fbp_effect_group::{token}",
        namespace="fbp_effect_group",
    )


def _fbp_stored_effect_group_id(rig, effect_id, instance_id=""):
    key = _fbp_effect_group_storage_key(effect_id, instance_id)
    if not rig or not key:
        return ""
    try:
        return str(rig.get(key, "") or "")
    except FBP_DATA_ERRORS:
        return ""


def _fbp_store_effect_group_id(rig, effect_id, group_id, instance_id=""):
    key = _fbp_effect_group_storage_key(effect_id, instance_id)
    if not rig or not key:
        return False
    group_id = str(group_id or "")
    try:
        current = str(rig.get(key, "") or "")
        if group_id:
            if current == group_id:
                return False
            rig[key] = group_id
            return True
        if key in rig:
            del rig[key]
            return True
    except FBP_DATA_ERRORS:
        return False
    return False


def _fbp_resolve_effect_group_id(
    rig, effect_id, owners, *, instance_id="", normalize=True
):
    """Resolve one exact group assignment without collapsing duplicate rows."""
    effect_id = fbp_normalize_effect_id(effect_id)
    instance_id = str(instance_id or "")
    owners = tuple(owner for owner in tuple(owners or ()) if owner is not None)
    stored = _fbp_stored_effect_group_id(rig, effect_id, instance_id)
    raw_owner_ids = [effect_group_id(owner) for owner in owners]
    owner_ids = list(dict.fromkeys(item for item in raw_owner_ids if item))
    owners_unanimous = bool(
        owners and owner_ids and all(item == owner_ids[0] for item in raw_owner_ids)
    )
    if stored and (stored in owner_ids or not owners_unanimous):
        group_id = stored
    elif owner_ids:
        group_id = owner_ids[0]
    else:
        group_id = stored
    if normalize:
        _fbp_store_effect_group_id(
            rig, effect_id, group_id, instance_id=instance_id
        )
        for owner in owners:
            assign_effect_group_id(owner, group_id)
    return group_id


def fbp_effect_group_id_for_rig(
    rig, effect_id, *, instance_id="", normalize=True
):
    """Return and optionally repair the group of one exact effect instance."""
    effect_id = fbp_normalize_effect_id(effect_id)
    instance_id = str(instance_id or "")
    owners = _fbp_effect_group_owners(rig, effect_id, instance_id)
    return _fbp_resolve_effect_group_id(
        rig, effect_id, owners,
        instance_id=instance_id,
        normalize=normalize,
    )


def _fbp_effect_group_record(rig, group_id):
    group_id = str(group_id or "")
    if not rig or not group_id or not hasattr(rig, "fbp_effect_groups"):
        return None
    try:
        return next(
            (item for item in rig.fbp_effect_groups
             if str(getattr(item, "group_id", "") or "") == group_id),
            None,
        )
    except FBP_DATA_ERRORS:
        return None


def _fbp_clean_effect_group_name(group_name):
    """Normalize one UI folder name before storing it in Blender RNA."""
    return " ".join(str(group_name or "").strip().split())[:64]


def _fbp_next_effect_group_name(rig):
    used = {
        _fbp_clean_effect_group_name(getattr(item, "group_name", ""))
        for item in getattr(rig, "fbp_effect_groups", ())
    } if rig else set()
    index = 1
    while f"Effect Group {index}" in used:
        index += 1
    return f"Effect Group {index}"


def fbp_ensure_effect_group_record(rig, group_id, group_name=""):
    """Ensure persistent per-rig metadata exists for one Effect Group."""
    group_id = str(group_id or "")
    if not rig or not group_id or not hasattr(rig, "fbp_effect_groups"):
        return None
    record = _fbp_effect_group_record(rig, group_id)
    clean_name = _fbp_clean_effect_group_name(group_name)
    if record is None:
        try:
            record = rig.fbp_effect_groups.add()
            record.group_id = group_id
            record.group_name = clean_name or _fbp_next_effect_group_name(rig)
        except FBP_DATA_ERRORS:
            return None
    elif clean_name and not _fbp_clean_effect_group_name(
        getattr(record, "group_name", "")
    ):
        try:
            record.group_name = clean_name
        except FBP_DATA_ERRORS:
            pass
    return record


def fbp_effect_group_name(rig, group_id):
    record = _fbp_effect_group_record(rig, group_id)
    return str(getattr(record, "group_name", "") or "") if record else ""


def fbp_effect_group_color_tag(rig, group_id):
    record = _fbp_effect_group_record(rig, group_id)
    return str(getattr(record, "color_tag", "NONE") or "NONE") if record else "NONE"


def fbp_effect_group_collapsed(rig, group_id):
    """Return the persistent UI collapse state for one Effect Group."""
    record = _fbp_effect_group_record(rig, group_id)
    return bool(getattr(record, "collapsed", False)) if record else False


def fbp_set_effect_group_name(rig, group_id, group_name):
    """Rename one existing group without changing membership or stack order."""
    group_id = str(group_id or "")
    group_name = _fbp_clean_effect_group_name(group_name)
    if not rig or not group_id or not group_name:
        return False
    record = _fbp_effect_group_record(rig, group_id)
    if record is None:
        return False
    current = str(getattr(record, "group_name", "") or "")
    if current == group_name:
        return True
    try:
        record.group_name = group_name
    except FBP_DATA_ERRORS:
        return False
    return str(getattr(record, "group_name", "") or "") == group_name


def fbp_set_effect_group_collapsed(rig, group_id, collapsed):
    """Persist a group collapse state while leaving effect data untouched."""
    record = _fbp_effect_group_record(rig, group_id)
    if record is None:
        return False
    collapsed = bool(collapsed)
    try:
        if bool(getattr(record, "collapsed", False)) == collapsed:
            return True
        record.collapsed = collapsed
    except FBP_DATA_ERRORS:
        return False
    return bool(getattr(record, "collapsed", False)) == collapsed


def fbp_set_effect_group_color_transactional(rigs, group_id, color_tag):
    """Assign one folder color to a shared Effect Group with rollback."""
    rigs = [rig for rig in tuple(rigs or ()) if rig]
    group_id = str(group_id or "")
    color_tag = str(color_tag or "NONE")
    valid_tags = {str(item[0]) for item in COLLECTION_COLOR_ENUM_ITEMS}
    if not rigs or not group_id or color_tag not in valid_tags:
        return False
    snapshots = {}
    for rig in rigs:
        record = _fbp_effect_group_record(rig, group_id)
        if record is None or not fbp_effect_group_members(rig, group_id):
            return False
        snapshots[rig] = str(getattr(record, "color_tag", "NONE") or "NONE")
    changed = False
    written = []
    for rig in rigs:
        record = _fbp_effect_group_record(rig, group_id)
        try:
            if str(getattr(record, "color_tag", "NONE") or "NONE") != color_tag:
                record.color_tag = color_tag
                changed = True
            written.append(rig)
        except FBP_DATA_ERRORS:
            for target in written:
                target_record = _fbp_effect_group_record(target, group_id)
                if target_record is not None:
                    try:
                        target_record.color_tag = snapshots[target]
                    except FBP_DATA_ERRORS:
                        pass
            return False
    for rig in rigs:
        fbp_sync_effect_items(rig, rigs if rig is rigs[0] else [rig])
    return changed or all(
        fbp_effect_group_color_tag(rig, group_id) == color_tag for rig in rigs
    )


def fbp_expand_effect_selection_to_groups(rig, effect_refs):
    """Expand touched concrete group members in stable stack order."""
    normalized = set(_fbp_normalize_effect_refs(effect_refs))
    if not rig or not normalized:
        return []
    groups = fbp_sync_effect_groups(rig)
    group_by_token = {
        token: group_id
        for group_id, members in groups.items()
        for token in members
    }
    touched_groups = {group_by_token.get(token, "") for token in normalized}
    touched_groups.discard("")
    for group_id in touched_groups:
        normalized.update(groups.get(group_id, ()))
    return [
        token
        for token in _fbp_mixed_effect_tokens(rig)
        if token in normalized
    ]


def fbp_rename_effect_group_transactional(rigs, group_id, group_name):
    """Rename a shared group on every selected layer with rollback."""
    rigs = [rig for rig in tuple(rigs or ()) if rig]
    group_id = str(group_id or "")
    group_name = _fbp_clean_effect_group_name(group_name)
    if not rigs or not group_id or not group_name:
        return False
    snapshots = {}
    for rig in rigs:
        record = _fbp_effect_group_record(rig, group_id)
        if record is None or not fbp_effect_group_members(rig, group_id):
            return False
        duplicate = any(
            str(getattr(item, "group_id", "") or "") != group_id
            and str(getattr(item, "group_name", "") or "").casefold() == group_name.casefold()
            for item in getattr(rig, "fbp_effect_groups", ())
        )
        if duplicate:
            return False
        snapshots[rig] = str(getattr(record, "group_name", "") or "")
    changed = []
    for rig in rigs:
        if fbp_set_effect_group_name(rig, group_id, group_name):
            changed.append(rig)
            continue
        for target in changed:
            fbp_set_effect_group_name(target, group_id, snapshots[target])
        return False
    for rig in rigs:
        fbp_sync_effect_items(rig, rigs if rig is rigs[0] else [rig])
    return True


def fbp_set_effect_group_id(
    rig, effect_id, group_id, *, instance_id="", group_name=""
):
    """Assign one exact effect row to a persistent organizational group."""
    effect_id = fbp_normalize_effect_id(effect_id)
    instance_id = str(instance_id or "")
    owners = _fbp_effect_group_owners(rig, effect_id, instance_id)
    if not owners:
        return False
    group_id = str(group_id or "")
    old_stored = _fbp_stored_effect_group_id(rig, effect_id, instance_id)
    old_owner_ids = [effect_group_id(owner) for owner in owners]
    _fbp_store_effect_group_id(
        rig, effect_id, group_id, instance_id=instance_id
    )
    for owner in owners:
        assign_effect_group_id(owner, group_id)
    consistent = (
        _fbp_stored_effect_group_id(rig, effect_id, instance_id) == group_id
        and all(effect_group_id(owner) == group_id for owner in owners)
    )
    if not consistent:
        _fbp_store_effect_group_id(
            rig, effect_id, old_stored, instance_id=instance_id
        )
        for owner, old_group_id in zip(owners, old_owner_ids, strict=True):
            assign_effect_group_id(owner, old_group_id)
        return False
    if group_id and fbp_ensure_effect_group_record(
        rig, group_id, group_name
    ) is None:
        _fbp_store_effect_group_id(
            rig, effect_id, old_stored, instance_id=instance_id
        )
        for owner, old_group_id in zip(owners, old_owner_ids, strict=True):
            assign_effect_group_id(owner, old_group_id)
        return False
    return True


def fbp_effect_group_members(rig, group_id, *, effect_ids=None):
    groups = fbp_sync_effect_groups(rig, effect_ids=effect_ids)
    return tuple(groups.get(str(group_id or ""), ()))


def fbp_effect_group_members_from_items(rig, group_id):
    """Read concrete group tokens from the transient UI mirror."""
    group_id = str(group_id or "")
    if not rig or not group_id or not hasattr(rig, "fbp_effects"):
        return ()
    result = []
    try:
        for item in rig.fbp_effects:
            if str(getattr(item, "group_id", "") or "") != group_id:
                continue
            effect_id = fbp_normalize_effect_id(getattr(item, "effect_id", ""))
            if not effect_id:
                continue
            instance_id = (
                str(getattr(item, "instance_id", "") or "")
                if _fbp_effect_uses_multi_instances(effect_id) else ""
            )
            result.append(_fbp_effect_ref(effect_id, instance_id))
    except FBP_DATA_ERRORS:
        return ()
    return tuple(result)


def _fbp_effect_group_state_signature(rig, effect_ids=()):
    """Return a compact signature of concrete group assignments."""
    if not rig:
        return ""
    records = {}
    try:
        records = {
            str(getattr(item, "group_id", "") or ""): (
                str(getattr(item, "group_name", "") or ""),
                bool(getattr(item, "collapsed", False)),
                str(getattr(item, "color_tag", "NONE") or "NONE"),
            )
            for item in getattr(rig, "fbp_effect_groups", ())
            if str(getattr(item, "group_id", "") or "")
        }
    except FBP_DATA_ERRORS:
        records = {}
    parts = []
    try:
        instances = fbp_effect_instance_records_for_rig(
            rig, effect_ids=effect_ids, ensure=False, sync_storage=False
        )
    except FBP_DATA_ERRORS:
        instances = ()
    for item in instances:
        effect_id = fbp_normalize_effect_id(item.get("effect_id", ""))
        if fbp_effect_definition(effect_id).get("kind") not in {"SHADER", "GEOMETRY"}:
            continue
        instance_id = (
            str(item.get("instance_id", "") or "")
            if _fbp_effect_uses_multi_instances(effect_id) else ""
        )
        group_id = _fbp_stored_effect_group_id(rig, effect_id, instance_id)
        name, collapsed, color_tag = records.get(group_id, ("", False, "NONE"))
        parts.append((_fbp_effect_ref(effect_id, instance_id), group_id, name, collapsed, color_tag))
    return repr(tuple(parts))
