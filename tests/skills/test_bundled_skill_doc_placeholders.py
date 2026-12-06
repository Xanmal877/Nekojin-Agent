"""Bundled skill files must not carry bare chat-role tags.

skill_view returns a skill's text verbatim, so a bundled doc containing an
angle-bracketed chat role name (the placeholder shape reported in #132504)
lands in every later request of the session; OpenRouter's gateway classifies
it as role-tag injection and 403s the whole conversation. Document such
placeholders in brace form instead, matching the precedent in
skills/autonomous-ai-agents/hermes-agent/references/native-mcp.md.

The pattern is assembled from fragments so this file never contains the literal.
"""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

ROLE_TAG = re.compile("<" + "/?(?:tool|system|assistant)" + ">", re.IGNORECASE)


def bundled_skill_texts() -> list[tuple[Path, str]]:
    # skill_view serves ANY file under a skill root, whatever its suffix, decoded via
    # _read_skill_text (utf-8-sig, errors="replace"), so scan everything the same way.
    texts = [
        (path, path.read_text(encoding="utf-8-sig", errors="replace"))
        for root in ("skills", "optional-skills", "plugins")
        for path in sorted((REPO_ROOT / root).rglob("*"))
        if path.is_file() and ".hub" not in path.parts
    ]
    assert texts, "bundled skills tree not found under skills/, optional-skills/ or plugins/"
    return texts


def test_bundled_skills_have_no_role_tag_placeholder():
    offenders = [
        f"{path.relative_to(REPO_ROOT)}:{lineno}"
        for path, text in bundled_skill_texts()
        for lineno, line in enumerate(text.splitlines(), start=1)
        if ROLE_TAG.search(line)
    ]
    assert offenders == [], (
        "bundled skill files contain an angle-bracketed chat role name (#132504);"
        f" use the brace form (e.g. {{tool}}) instead: {offenders}"
    )


