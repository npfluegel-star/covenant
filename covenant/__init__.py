"""Covenant — a default-deny policy gate for treasury hedging decisions.

Top-level package. Intentionally empty: subpackages (`policy`, `instruments`,
`market`, `ledger`, `eval`, `compiler`) are imported explicitly by their users so
that the import-linter contracts in CI can prove `policy.*` never reaches
`compiler.*` or any LLM SDK.
"""
