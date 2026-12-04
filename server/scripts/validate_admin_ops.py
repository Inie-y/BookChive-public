"""
SCRIPT_CLASS: validation/audit
DESTRUCTIVE: no (read-only; checks consistency between API, Admin UI, manage.py)
DRY_RUN_DEFAULT: n/a (report-only; exit 0 = clean, exit 1 = drift detected)
MANAGE_REGISTERED: no (run as CI check: python scripts/validate_admin_ops.py)

Validate that Admin UI ops and manage.py CLI are internally consistent.

Checks:
  1. Admin UI manage-kind op ids must all exist in api/manage_ops.py
     _MANAGE_OPS
  2. manage.py dispatch branches must all appear in the help string
  3. manage.py help entries must all have dispatch branches
  4. every _MANAGE_OPS entry's first 'args' token must be a real manage.py
     command (in _DISPATCH or _SCRIPT_COMMANDS) -- otherwise the op errors
     at click time even though check 1 passes (audit finding 2026-09-03)

Run: python scripts/validate_admin_ops.py
Exit 0 = clean, Exit 1 = drift detected.
"""
import re
import sys
import glob
import pathlib
import importlib.util

# SERVER_ROOT (scripts/ -> server/) for finding api/manage_ops.py -- REPO_ROOT
# (one level up) for design/, which stays at the true repo root until
# repo-restructure sub-item 3 moves it under client/.
SERVER_ROOT = pathlib.Path(__file__).parent.parent
REPO_ROOT = SERVER_ROOT.parent


def _manage_ops_keys() -> set[str]:
    src = (SERVER_ROOT / "api" / "manage_ops.py").read_text(encoding="utf-8")
    start = src.index("_MANAGE_OPS: dict")
    depth = 0
    i = start
    while i < len(src):
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
            if depth == 0:
                break
        i += 1
    block = src[start : i + 1]
    return set(re.findall(r"^\s+'([\w-]+)'\s*:\s*\{", block, re.MULTILINE))


# _MANAGE_OPS 'args' tokens that intentionally do NOT map to a manage.py
# command -- they're plan-only ops run via /api/admin/ops/<op>/preview +
# /apply, and api/run.py::_job_manage_op raises _BadRequest before ever
# shelling out. Keep in sync with that function's own guard.
_PLAN_ONLY_ARGS = {"encoding-health"}


def _manage_ops_first_args() -> set[str]:
    """The first token of every _MANAGE_OPS entry's 'args' list -- i.e. the
    manage.py subcommand each op actually shells out to (minus the plan-only
    ops that never reach a subprocess)."""
    src = (SERVER_ROOT / "api" / "manage_ops.py").read_text(encoding="utf-8")
    start = src.index("_MANAGE_OPS: dict")
    block = _extract_dict_block(src, src.index("{", start))
    found = set(re.findall(r"'args'\s*:\s*\[\s*'([\w.-]+)'", block))
    return found - _PLAN_ONLY_ARGS


def _ui_manage_ids() -> set[str]:
    id_kind = re.compile(
        r"\{[^}]*?id:\s*[\"']([\w-]+)[\"']\s*,[^}]*?kind:\s*[\"']manage[\"'][^}]*?\}",
        re.DOTALL,
    )
    ids: set[str] = set()
    for f in glob.glob(
        str(REPO_ROOT / "design" / "screens" / "admin" / "**" / "*.tsx"), recursive=True
    ):
        ids.update(id_kind.findall(pathlib.Path(f).read_text(encoding="utf-8")))
    return ids


def _extract_dict_block(src: str, start: int) -> str:
    depth = 0
    i = start
    while i < len(src):
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
            if depth == 0:
                break
        i += 1
    return src[start : i + 1]


def _manage_py_dispatch() -> set[str]:
    src = (SERVER_ROOT / "manage.py").read_text(encoding="utf-8", errors="replace")
    dispatch = set(re.findall(r'(?:if|elif) cmd == "([\w-]+)"', src))

    # _SCRIPT_COMMANDS registry (double-quoted keys)
    if "_SCRIPT_COMMANDS:" in src:
        block = _extract_dict_block(src, src.index("_SCRIPT_COMMANDS:"))
        dispatch.update(re.findall(r'^\s*"([\w-]+)"\s*:', block, re.MULTILINE))

    # _DISPATCH registry (single-quoted keys)
    if "_DISPATCH:" in src:
        block = _extract_dict_block(src, src.index("_DISPATCH:"))
        dispatch.update(re.findall(r"^\s*'([\w-]+)'\s*:", block, re.MULTILINE))

    return dispatch


def _manage_py_help_cmds() -> set[str]:
    spec = importlib.util.spec_from_file_location("manage_for_validation", SERVER_ROOT / "manage.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load manage.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    commands: set[str] = set()
    for section in module._HELP_SECTIONS:
        for entry in section.entries:
            commands.add(str(entry.command).split()[0])
    return commands


def main() -> int:
    errors: list[str] = []

    manage_keys = _manage_ops_keys()
    ui_manage = _ui_manage_ids()
    dispatch = _manage_py_dispatch()
    help_cmds = _manage_py_help_cmds()

    # Check 1: UI manage-kind ids ⊆ _MANAGE_OPS
    missing_from_allowlist = ui_manage - manage_keys
    if missing_from_allowlist:
        errors.append(
            f"[FAIL] Admin UI manage-kind op ids not in _MANAGE_OPS "
            f"(will 400 when clicked): {sorted(missing_from_allowlist)}"
        )

    # Check 2: manage.py dispatch ⊆ help
    dispatched_not_in_help = dispatch - help_cmds
    if dispatched_not_in_help:
        errors.append(
            f"[WARN] manage.py commands dispatched but missing from help: "
            f"{sorted(dispatched_not_in_help)}"
        )

    # Check 3: manage.py help ⊆ dispatch
    help_not_dispatched = help_cmds - dispatch
    if help_not_dispatched:
        errors.append(
            f"[WARN] manage.py help mentions commands with no dispatch branch: "
            f"{sorted(help_not_dispatched)}"
        )

    # Check 4: every _MANAGE_OPS 'args'[0] must be a real manage.py command.
    # Check 1 only proves the UI id is in _MANAGE_OPS -- it says nothing about
    # whether that entry's args actually point at a live subcommand. If a
    # manage.py command is renamed/removed but its _MANAGE_OPS entry is left
    # behind, the op still passes checks 1-3 yet errors the moment it runs
    # (manage.py main() exits 1 on an unknown command -> RuntimeError).
    ops_args = _manage_ops_first_args()
    args_not_dispatched = ops_args - dispatch
    if args_not_dispatched:
        errors.append(
            f"[FAIL] _MANAGE_OPS entries point at manage.py commands that "
            f"don't exist (will error when clicked): {sorted(args_not_dispatched)}"
        )

    if errors:
        for e in errors:
            print(e)
        return 1

    print(
        f"[OK] _MANAGE_OPS: {len(manage_keys)} keys "
        f"({len(ops_args)} distinct manage.py cmds, all live), "
        f"UI manage ops: {len(ui_manage)}, "
        f"manage.py dispatch: {len(dispatch)} cmds - no drift."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
