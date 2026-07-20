"""Proof that the wall-clock checker actually fires.

The regex this replaced was fail-open: every bypass below slipped through it.
A checker with no proof it fires is the same bug one level up, so each of the
six verified bypass forms gets its own assertion here, plus negatives that must
stay clean.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "check_wallclock.py"

sys.path.insert(0, str(REPO_ROOT / "scripts"))

import check_wallclock  # noqa: E402


def _check(source: str, tmp_path: Path, name: str = "sample.py"):
    path = tmp_path / name
    path.write_text(source, encoding="utf-8")
    return check_wallclock.check_source(path.read_text(encoding="utf-8"), path)


# --------------------------------------------------------------------------
# The six bypasses the critic executed against the old regex. All must fire.
# --------------------------------------------------------------------------

BYPASSES = {
    "from-import-alias": "from datetime import datetime as _d\n\n\ndef f():\n    return _d.now()\n",
    "assign-alias-from-import": (
        "from datetime import datetime\n\n\ndef f():\n    d = datetime\n    return d.now()\n"
    ),
    "assign-alias-dotted": (
        "import datetime\n\n\ndef f():\n    d = datetime.datetime\n    return d.now()\n"
    ),
    "extra-space": (
        "import datetime\n\n\ndef f():\n    d = datetime.datetime\n    return d .now()\n"
    ),
    "time-alias": "import time\n\n\ndef f():\n    t = time\n    return t.time()\n",
    "dunder-import-getattr": (
        'def f():\n    now = getattr(__import__("datetime"), "datetime").now\n    return now()\n'
    ),
}


@pytest.mark.parametrize("label", sorted(BYPASSES))
def test_bypass_is_flagged(label: str, tmp_path: Path) -> None:
    violations = _check(BYPASSES[label], tmp_path)
    assert violations, f"bypass {label!r} was NOT flagged"


def test_plain_calls_still_flagged(tmp_path: Path) -> None:
    source = (
        "import datetime\n"
        "import time\n"
        "\n"
        "a = datetime.datetime.now()\n"
        "b = datetime.datetime.utcnow()\n"
        "c = datetime.date.today()\n"
        "d = time.monotonic()\n"
        "e = time.perf_counter()\n"
        "g = time.time_ns()\n"
    )
    lines = {v.lineno for v in _check(source, tmp_path)}
    assert lines == {4, 5, 6, 7, 8, 9}


def test_bound_method_without_call_is_flagged(tmp_path: Path) -> None:
    source = "from datetime import datetime as _d\n\nclock = _d.now\n"
    assert _check(source, tmp_path)


@pytest.mark.parametrize(
    "source",
    [
        "import importlib\n\nm = importlib.import_module('datetime')\n",
        "from importlib import import_module\n\nm = import_module('time')\n",
        "x = eval('1 + 1')\n",
        "exec('x = 1')\n",
    ],
)
def test_dynamic_escapes_are_flagged(source: str, tmp_path: Path) -> None:
    assert _check(source, tmp_path)


# --------------------------------------------------------------------------
# Negatives: legitimate policy-engine code must stay clean.
# --------------------------------------------------------------------------


def test_as_of_parameter_is_clean(tmp_path: Path) -> None:
    source = (
        "from datetime import datetime\n"
        "\n"
        "\n"
        "def evaluate(as_of: datetime) -> datetime:\n"
        "    return as_of\n"
    )
    assert _check(source, tmp_path) == []


def test_datetime_as_annotation_only_is_clean(tmp_path: Path) -> None:
    source = (
        "from __future__ import annotations\n"
        "\n"
        "import datetime\n"
        "from dataclasses import dataclass\n"
        "\n"
        "\n"
        "@dataclass(frozen=True)\n"
        "class Decision:\n"
        "    as_of: datetime.datetime\n"
    )
    assert _check(source, tmp_path) == []


def test_variable_named_now_is_clean(tmp_path: Path) -> None:
    source = (
        "def evaluate(as_of):\n"
        "    now = as_of\n"
        "    today = now\n"
        "    return today\n"
    )
    assert _check(source, tmp_path) == []


def test_datetime_constructor_is_clean(tmp_path: Path) -> None:
    source = "import datetime\n\nEPOCH = datetime.datetime(2026, 1, 1)\n"
    assert _check(source, tmp_path) == []


def test_local_module_named_eval_is_not_the_builtin(tmp_path: Path) -> None:
    """covenant/policy/dsl/eval.py owns the name `eval`; that is not a violation."""
    source = "def eval(node):\n    return node\n"
    assert _check(source, tmp_path) == []


# --------------------------------------------------------------------------
# The real tree, and the CLI contract.
# --------------------------------------------------------------------------


def test_real_policy_tree_is_clean() -> None:
    assert check_wallclock.check_path(REPO_ROOT / "covenant" / "policy") == []


def test_cli_exits_nonzero_on_violation(tmp_path: Path) -> None:
    bad = tmp_path / "bad.py"
    bad.write_text("from datetime import datetime as _d\n\nx = _d.now()\n", encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(tmp_path)],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "bad.py:3:" in result.stdout


def test_cli_exits_zero_on_real_policy_tree() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "covenant/policy"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.startswith("ok:")
