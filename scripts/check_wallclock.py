#!/usr/bin/env python3
"""AST-based wall-clock read detector for ``covenant/policy/``.

Why this exists
---------------
Replay determinism (§5) requires that every timestamp used by the policy engine
is *injected* (``Decision.as_of``) and never read from the host clock.
import-linter cannot enforce this: the dangerous surface is attribute-access
*calls* (``datetime.datetime.now()``), not imports. The previous enforcement was
a ``grep`` regex, which was fail-open — ``from datetime import datetime as _d;
_d.now()`` and every other rename slipped straight through.

What this catches
-----------------
* Calls whose callee resolves, through the module's binding table, to one of the
  banned clock functions (``datetime.datetime.now/utcnow/today``,
  ``datetime.date.today``, ``time.time/monotonic/perf_counter/time_ns``).
  The binding table tracks ``import X``, ``import X as Y``,
  ``from X import Y``, ``from X import Y as Z``, and simple module-level or
  local assignment aliases (``d = datetime``, ``d = datetime.datetime``,
  chained through other aliases).
* Bare references to a banned function even when not immediately called
  (``f = _d.now``) — capturing the bound method is the same escape.
* Any use of ``__import__``, ``importlib.import_module``, ``eval`` or ``exec``
  anywhere under the checked root. A total, side-effect-free policy engine has
  no legitimate need for these, and each of them defeats static analysis
  outright. They are violations in their own right, not heuristics.

What this does NOT catch (honest residual limits)
-------------------------------------------------
General alias resolution in Python is undecidable, and this checker makes no
claim to solve it. Specifically it does not track:

* aliases that flow through data structures or calls
  (``fns = {"n": _d.now}; fns["n"]()``, ``f = pick(_d.now); f()``);
* names rebound conditionally or in a loop (the table keeps the last binding it
  sees in source order, not a flow-sensitive one);
* clock reads reached *indirectly* through a helper in another package that
  ``covenant/policy/`` merely calls (only files under the checked root are
  parsed — the import-linter ``time``-is-forbidden contract is the half that
  covers reaching ``time`` via imports);
* ``getattr``-based lookups on a *legitimately imported* module
  (``getattr(datetime.datetime, "now")``) — only the ``__import__`` form of that
  trick is flagged, via the dynamic-import ban.

The dynamic-import/eval ban is what closes most of that remaining gap: the
un-tracked escapes above all require either dynamic lookup (banned outright) or
deliberately obfuscated indirection that a code reviewer would see. This is a
strong partial check, not a proof. Treat it as such.
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

# Fully-qualified callables that read the host clock.
BANNED_TARGETS: frozenset[str] = frozenset(
    {
        "datetime.datetime.now",
        "datetime.datetime.utcnow",
        "datetime.datetime.today",
        "datetime.date.today",
        "time.time",
        "time.monotonic",
        "time.perf_counter",
        "time.time_ns",
    }
)

# Names whose mere use defeats static analysis; banned outright under the root.
BANNED_DYNAMIC: frozenset[str] = frozenset(
    {"__import__", "eval", "exec", "importlib.import_module"}
)


class Violation:
    __slots__ = ("path", "lineno", "detail")

    def __init__(self, path: Path, lineno: int, detail: str) -> None:
        self.path = path
        self.lineno = lineno
        self.detail = detail

    def __str__(self) -> str:
        return f"{self.path}:{self.lineno}: {self.detail}"


def _dotted(node: ast.AST) -> str | None:
    """Render ``a.b.c`` attribute/name chains as a dotted string."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return f"{base}.{node.attr}" if base else None
    return None


class _Bindings:
    """Maps a local dotted name back to its origin dotted name."""

    def __init__(self) -> None:
        self._table: dict[str, str] = {}

    def bind(self, local: str, origin: str) -> None:
        self._table[local] = self.resolve(origin)

    def resolve(self, dotted: str, _depth: int = 0) -> str:
        if _depth > 16:  # pathological alias chain; give up rather than loop
            return dotted
        parts = dotted.split(".")
        # Longest-prefix match so `d.now` resolves via a binding for `d`.
        for i in range(len(parts), 0, -1):
            head = ".".join(parts[:i])
            if head in self._table:
                target = self._table[head]
                if target == head:
                    break
                rest = parts[i:]
                expanded = ".".join([target, *rest]) if rest else target
                # `from datetime import datetime` binds datetime -> datetime.datetime;
                # re-resolving would recurse forever. A target that re-uses its own
                # local name as its head is terminal.
                if target.split(".")[0] == head:
                    if dotted == target or dotted.startswith(target + "."):
                        return dotted  # already fully expanded
                    return expanded
                return self.resolve(expanded, _depth + 1)
        return dotted


def _collect_shadowed(tree: ast.AST) -> set[str]:
    """Names the module defines itself, so a bare `eval` is not the builtin.

    ``covenant/policy/dsl/eval.py`` legitimately owns the name ``eval``; without
    this the builtin ban would fire on the project's own module.
    """
    shadowed: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            shadowed.add(node.name)
        elif isinstance(node, ast.arg):
            shadowed.add(node.arg)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                shadowed.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    shadowed.add(target.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            shadowed.add(node.target.id)
    return shadowed


def _collect_bindings(tree: ast.AST) -> _Bindings:
    bindings = _Bindings()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bindings.bind(alias.asname or alias.name.split(".")[0],
                              alias.name if alias.asname else alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # relative import — not a stdlib clock source
                continue
            module = node.module or ""
            for alias in node.names:
                origin = f"{module}.{alias.name}" if module else alias.name
                bindings.bind(alias.asname or alias.name, origin)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            value = node.value
            if value is None:
                continue
            origin = _dotted(value)
            if origin is None:
                continue
            for target in targets:
                local = _dotted(target)
                if local is not None:
                    bindings.bind(local, origin)
    return bindings


def check_source(source: str, path: Path) -> list[Violation]:
    """Return every violation found in ``source``. Pure; does not touch disk."""
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError as exc:  # a file we cannot parse is not a file we can clear
        return [Violation(path, exc.lineno or 0, f"could not parse: {exc.msg}")]

    bindings = _collect_bindings(tree)
    shadowed = _collect_shadowed(tree)
    violations: list[Violation] = []
    seen: set[tuple[int, str]] = set()

    def record(lineno: int, detail: str) -> None:
        key = (lineno, detail)
        if key not in seen:
            seen.add(key)
            violations.append(Violation(path, lineno, detail))

    for node in ast.walk(tree):
        # Any expression naming a banned clock function, called or not.
        if isinstance(node, (ast.Name, ast.Attribute)):
            dotted = _dotted(node)
            if dotted is None:
                continue
            resolved = bindings.resolve(dotted)
            if resolved in BANNED_TARGETS:
                record(
                    node.lineno,
                    f"wall-clock read `{dotted}` resolves to `{resolved}`",
                )
            elif resolved in BANNED_DYNAMIC or (
                dotted in BANNED_DYNAMIC
                and resolved == dotted
                and dotted not in shadowed
            ):
                shown = resolved if resolved in BANNED_DYNAMIC else dotted
                record(
                    node.lineno,
                    f"dynamic import/exec `{dotted}` (`{shown}`) is banned in "
                    "the policy engine — it defeats static analysis",
                )

    violations.sort(key=lambda v: (v.lineno, v.detail))
    return violations


def check_path(root: Path) -> list[Violation]:
    violations: list[Violation] = []
    if root.is_file():
        files = [root]
    else:
        files = sorted(root.rglob("*.py"))
    for file in files:
        if "__pycache__" in file.parts:
            continue
        violations.extend(check_source(file.read_text(encoding="utf-8"), file))
    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "root",
        nargs="?",
        default="covenant/policy",
        help="file or directory to check (default: covenant/policy)",
    )
    args = parser.parse_args(argv)
    root = Path(args.root)
    if not root.exists():
        print(f"ok: {root} does not exist — nothing to check")
        return 0

    violations = check_path(root)
    if violations:
        for violation in violations:
            print(str(violation))
        print(
            f"FAIL: {len(violations)} wall-clock/dynamic-import violation(s) in "
            f"{root} — time must be injected (Decision.as_of).",
            file=sys.stderr,
        )
        return 1

    count = 1 if root.is_file() else sum(
        1 for p in root.rglob("*.py") if "__pycache__" not in p.parts
    )
    print(f"ok: no wall-clock reads in {root} ({count} file(s) checked)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
