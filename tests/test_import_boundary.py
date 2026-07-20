"""The LLM is never in the evaluation path — proven mechanically, in-repo.

This is the test half of invariant 2 ("Generator != evaluator"). ``.importlinter`` holds the
same contract, but a *forbidden* contract naming modules that do not exist in the graph can
pass while enforcing nothing. That is a fail-open guarantee: green CI, no protection. So this
test re-proves the boundary independently and from source.

Two deliberate design choices:

1. **AST, not import.** Every module under ``covenant/policy``, ``covenant/ledger`` and
   ``covenant/instruments`` is read and ``ast.parse``d. Nothing is imported. Importing is both
   unreliable (sibling modules may be mid-write, or raise at import time) and *weaker* — a
   lazy ``import anthropic`` inside a function body never executes, so an import-time check
   would miss exactly the sneakiest violation. The AST sees it.

2. **Never vacuous.** A missing package directory skips *that root* with an explicit reason.
   A directory that exists but contains no modules is reported, not silently passed. And the
   suite hard-fails if the whole sweep ended up examining zero modules — a check that proves
   nothing must not read green.

``test_checker_fires_on_a_real_violation`` is the load-bearing test: it runs the same checker
over synthetic files that DO violate the boundary and asserts they are flagged. Without it,
this file could be a no-op and nobody would know.
"""

from __future__ import annotations

import ast
import pathlib

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
PKG_ROOT = REPO_ROOT / "covenant"

#: Top-level third-party modules that must be unreachable from the evaluation path.
FORBIDDEN_TOP_LEVEL = frozenset({"anthropic", "openai"})

#: The in-repo package where the LLM lives. Forbidden as a module or as any submodule.
FORBIDDEN_INTERNAL = "covenant.compiler"

#: The three packages that decide, record, and describe risk.
GUARDED_PACKAGES = ("policy", "ledger", "instruments")


# --------------------------------------------------------------------------------------- #
# The checker
# --------------------------------------------------------------------------------------- #

def _is_forbidden(dotted: str) -> bool:
    """True if a fully-qualified module name is on the wrong side of the boundary."""
    if not dotted:
        return False
    head = dotted.split(".", 1)[0]
    if head in FORBIDDEN_TOP_LEVEL:
        return True
    return dotted == FORBIDDEN_INTERNAL or dotted.startswith(FORBIDDEN_INTERNAL + ".")


def _resolve_relative(module: str | None, level: int, package: str) -> str:
    """Resolve ``from ..x import y`` against the importing module's package.

    ``package`` is the dotted package containing the source file (e.g. ``covenant.policy.dsl``).
    """
    if level == 0:
        return module or ""
    parts = package.split(".")
    # level 1 == current package; each extra level walks up one.
    base = parts[: len(parts) - (level - 1)] if level > 1 else parts
    return ".".join([*base, module]) if module else ".".join(base)


def forbidden_imports(source: str, package: str = "covenant.policy") -> list[tuple[int, str]]:
    """Return ``(lineno, module)`` for every forbidden import in ``source``.

    Catches ``import X``, ``import X.Y``, ``from X import ...``, relative ``from ..X import``,
    imports nested inside functions/classes/``try``/``if TYPE_CHECKING`` — anything the parser
    can see. ``package`` is the dotted package of the file, used to resolve relative imports.

    Syntactically invalid source raises ``SyntaxError``; callers treat that as a hard failure
    rather than a pass, because an unparseable module is an unchecked module.
    """
    tree = ast.parse(source)
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _is_forbidden(alias.name):
                    hits.append((node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom):
            resolved = _resolve_relative(node.module, node.level or 0, package)
            if _is_forbidden(resolved):
                hits.append((node.lineno, resolved))
            else:
                # `from covenant import compiler` / `from . import compiler`
                for alias in node.names:
                    candidate = f"{resolved}.{alias.name}" if resolved else alias.name
                    if _is_forbidden(candidate):
                        hits.append((node.lineno, candidate))
    return hits


def _dotted_package(path: pathlib.Path) -> str:
    """Dotted package name of the directory containing ``path``, relative to the repo root."""
    rel = path.resolve().relative_to(REPO_ROOT)
    return ".".join(rel.parent.parts)


def _modules_under(pkg_dir: pathlib.Path) -> list[pathlib.Path]:
    return sorted(p for p in pkg_dir.rglob("*.py") if p.is_file())


# --------------------------------------------------------------------------------------- #
# The boundary itself
# --------------------------------------------------------------------------------------- #

@pytest.mark.parametrize("pkg_name", GUARDED_PACKAGES)
def test_guarded_package_never_reaches_the_llm(pkg_name: str) -> None:
    """No module under policy/, ledger/ or instruments/ may import the LLM side."""
    pkg_dir = PKG_ROOT / pkg_name
    if not pkg_dir.is_dir():
        pytest.skip(
            f"covenant/{pkg_name}/ does not exist yet (build-out in progress) — "
            f"nothing to check. This skip is NOT a pass; the boundary for this package "
            f"becomes enforced the moment the directory appears."
        )

    modules = _modules_under(pkg_dir)
    if not modules:
        # Explicit and loud, never silent: an empty guarded package is a real state during
        # build-out, but it must be visible in the report rather than masquerading as proof.
        pytest.skip(
            f"covenant/{pkg_name}/ exists but contains no .py modules — vacuously clean. "
            f"Reported, not silently passed."
        )

    violations: list[str] = []
    for mod in modules:
        source = mod.read_text(encoding="utf-8")
        for lineno, name in forbidden_imports(source, _dotted_package(mod)):
            violations.append(f"{mod.relative_to(REPO_ROOT)}:{lineno}: imports {name!r}")

    assert not violations, (
        "The LLM is in the evaluation path. This breaks invariant 2 "
        "(generator != evaluator). Restructure the code — do NOT relax the contract:\n  "
        + "\n  ".join(violations)
    )


def test_the_sweep_examined_something() -> None:
    """The whole check must not be vacuous.

    If every guarded package were absent or empty, all the tests above would skip and the
    suite would read green while proving nothing. That is precisely the fail-open failure
    this file exists to prevent, so it is an outright failure here.
    """
    scanned = [
        m
        for name in GUARDED_PACKAGES
        if (PKG_ROOT / name).is_dir()
        for m in _modules_under(PKG_ROOT / name)
    ]
    assert scanned, (
        "The import-boundary sweep examined ZERO modules. The guarantee is unverified, "
        "not verified. Do not treat this suite as green."
    )


def test_compiler_package_exists_so_the_contract_has_a_target() -> None:
    """``.importlinter`` names ``covenant.compiler`` as forbidden; it must be a real module.

    A forbidden-import contract whose target is absent from the module graph can pass while
    enforcing nothing.
    """
    assert (PKG_ROOT / "compiler" / "__init__.py").is_file(), (
        "covenant/compiler/ is missing — the 'LLM is never in the evaluation path' "
        "contract has no resolvable target and may pass vacuously."
    )
    assert (PKG_ROOT / "compiler" / "llm.py").is_file()


def test_compiler_imports_without_the_anthropic_dependency() -> None:
    """The compiler package must import cleanly with ``anthropic`` uninstalled.

    The lazy import inside ``AnthropicLLM.__init__`` is what makes this true. It is still
    statically visible to the AST checker and to grimp, which is what makes the contract real.
    """
    import importlib

    mod = importlib.import_module("covenant.compiler.llm")
    assert hasattr(mod, "LLM") and hasattr(mod, "MockLLM")

    source = (PKG_ROOT / "compiler" / "llm.py").read_text(encoding="utf-8")
    assert forbidden_imports(source, "covenant.compiler"), (
        "covenant/compiler/llm.py contains no statically visible 'anthropic' import, so the "
        "import-linter contract has nothing to resolve. Do not hide it behind a string."
    )


def test_mock_llm_records_calls_and_needs_no_api_key() -> None:
    """House pattern sanity: tests drive the compiler with a fake, never a live model."""
    from covenant.compiler.llm import MockLLM

    llm = MockLLM(lambda system, prompt: "ok")
    assert llm.complete("sys", "hello") == "ok"
    assert llm.calls == [("sys", "hello")]


# --------------------------------------------------------------------------------------- #
# Proof that the checker actually fires. Non-negotiable.
# --------------------------------------------------------------------------------------- #

VIOLATING_SOURCES = {
    "plain import": "import anthropic\n",
    "dotted import": "import anthropic.types\n",
    "openai": "import openai\n",
    "from import": "from openai import OpenAI\n",
    "internal absolute": "from covenant.compiler.llm import LLM\n",
    "internal package": "import covenant.compiler\n",
    "from covenant import compiler": "from covenant import compiler\n",
    # From covenant/policy/dsl/*.py, three dots resolves to covenant.compiler.
    "relative": "from ...compiler import ratify\n",
    "relative module": "from ...compiler.llm import LLM\n",
    "lazy, inside a function": (
        "def build():\n    import anthropic\n    return anthropic.Anthropic()\n"
    ),
    "hidden under TYPE_CHECKING": (
        "from typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n    from covenant.compiler.llm import LLM\n"
    ),
    "hidden in a try/except": (
        "try:\n    import anthropic\nexcept ImportError:\n    anthropic = None\n"
    ),
    "aliased": "import anthropic as _a\n",
}

CLEAN_SOURCES = {
    "sibling engine import": "from covenant.policy.facts import Fact\n",
    "stdlib": "import decimal\nfrom dataclasses import dataclass\n",
    "lookalike name": "import anthropic_lookalike\nimport openaiy\n",
    "attribute named compiler": "import covenant.policy\nx = covenant.policy.compiler_version\n",
}


@pytest.mark.parametrize("label", sorted(VIOLATING_SOURCES))
def test_checker_fires_on_a_real_violation(label: str, tmp_path: pathlib.Path) -> None:
    """Write a file that DOES violate the boundary and assert the checker flags it.

    Without this, ``forbidden_imports`` could return ``[]`` unconditionally and every test
    above would pass while enforcing nothing.
    """
    src = VIOLATING_SOURCES[label]
    f = tmp_path / "offender.py"
    f.write_text(src, encoding="utf-8")

    hits = forbidden_imports(f.read_text(encoding="utf-8"), "covenant.policy.dsl")
    assert hits, f"checker did NOT flag a real violation ({label}): {src!r}"


@pytest.mark.parametrize("label", sorted(CLEAN_SOURCES))
def test_checker_does_not_cry_wolf(label: str) -> None:
    """A checker that flags everything is as useless as one that flags nothing."""
    assert not forbidden_imports(CLEAN_SOURCES[label], "covenant.policy")


def test_checker_flags_a_planted_violation_in_a_real_guarded_tree(
    tmp_path: pathlib.Path,
) -> None:
    """End-to-end: plant an offender in a fake covenant/policy tree and sweep it.

    Exercises the directory walk, not just the parser — the walk is the other place this
    could silently do nothing.
    """
    pkg = tmp_path / "covenant" / "policy"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "clean.py").write_text("import decimal\n", encoding="utf-8")
    (pkg / "gate.py").write_text(
        "def explain():\n    import anthropic\n    return anthropic\n", encoding="utf-8"
    )

    found = [
        (p.name, hits)
        for p in sorted(pkg.rglob("*.py"))
        if (hits := forbidden_imports(p.read_text(encoding="utf-8"), "covenant.policy"))
    ]
    assert [name for name, _ in found] == ["gate.py"]
