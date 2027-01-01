"""Every ``module.name`` the add-on reads from its own modules must exist.

The add-on reaches many functions through a module object
(``_geometry_nodes_module().name``). Ruff cannot see a name that moved to
another file, so such a call only fails when its panel or button runs.
"""

import ast
import importlib
import os
import sys
import traceback
import types
from pathlib import Path

INSTALLED_PACKAGE = os.environ.get("FBP_TEST_INSTALLED") == "1"
PACKAGE_NAME = os.environ.get(
    "FBP_TEST_PACKAGE",
    "bl_ext.fbp_audit.frame_by_plane" if INSTALLED_PACKAGE else "frame_by_plane",
)
if not INSTALLED_PACKAGE:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

addon = importlib.import_module(PACKAGE_NAME)
ROOT = Path(addon.__file__).resolve().parent


def own_module(level, name):
    """An add-on module named by a relative import, or None."""
    if level != 1:
        return None
    try:
        return importlib.import_module("." + name, PACKAGE_NAME) if name else addon
    except ImportError:
        return None


def module_getters(tree, module):
    """Functions without arguments that only import and return a module."""
    getters = {}
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef) or node.args.args or len(node.body) > 4:
            continue
        if not any(isinstance(item, ast.ImportFrom) for item in node.body):
            continue
        # Only call what hands back the name it imported: calling register()
        # would register the classes of an installed add-on a second time.
        last = node.body[-1]
        if not isinstance(last, ast.Return) or not isinstance(last.value, ast.Name):
            continue
        value = getattr(module, node.name)()
        if isinstance(value, types.ModuleType):
            getters[node.name] = value
    return getters


def check_file(path):
    """Return ``(missing references, checked references)`` of one file."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    module = importlib.import_module(f"{PACKAGE_NAME}.{path.stem}")
    getters = module_getters(tree, module)
    missing, checked = [], 0

    def returned_module(node):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.args:
            return getters.get(node.func.id)
        return None

    # A function's own ``geo = _geo()`` must not leak into the next function.
    functions = [
        node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.Lambda))
    ]
    for scope in functions:
        names = {}
        nodes = list(ast.walk(scope))
        rebound = {item.arg for item in nodes if isinstance(item, ast.arg)}
        for node in nodes:
            if isinstance(node, ast.ImportFrom):
                source = own_module(node.level, node.module)
                if source is None:
                    continue
                for alias in node.names:
                    checked += 1
                    value = getattr(source, alias.name, None)
                    if value is None and not hasattr(source, alias.name):
                        value = own_module(1, alias.name) if not node.module else None
                        if value is None:
                            missing.append(f"{path.name}:{node.lineno} {source.__name__}.{alias.name}")
                    if isinstance(value, types.ModuleType):
                        names[alias.asname or alias.name] = value
            elif isinstance(node, ast.Assign):
                value = returned_module(node.value)
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        if value is None:
                            rebound.add(target.id)
                        else:
                            names[target.id] = value
        for node in nodes:
            if not isinstance(node, ast.Attribute) or not isinstance(node.ctx, ast.Load):
                continue
            owner = returned_module(node.value)
            if owner is None and isinstance(node.value, ast.Name) and node.value.id not in rebound:
                owner = names.get(node.value.id)
            if owner is None or not owner.__name__.startswith(PACKAGE_NAME):
                continue
            checked += 1
            if not hasattr(owner, node.attr):
                missing.append(f"{path.name}:{node.lineno} {owner.__name__}.{node.attr}")
    return missing, checked


try:
    missing, checked = set(), 0
    for path in sorted(ROOT.glob("*.py")):
        if path.stem == "__init__":
            continue
        found, count = check_file(path)
        missing.update(found)
        checked += count
    assert checked > 1000, f"only {checked} references checked"
    assert not missing, "names that do not exist:\n" + "\n".join(sorted(missing))
    print(f"FBPTEST module_references: PASS ({checked} references)")
except Exception:
    traceback.print_exc()
    print("FBPTEST module_references: FAIL")
    sys.exit(1)
