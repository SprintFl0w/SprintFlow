"""Sprinty agent skills — instruction packs injected into the system prompt.

A skill is a markdown file in this package with a tiny YAML frontmatter
(``name`` / ``title`` / ``description`` / ``requires``). Skills teach the
agent HOW to use a capability that is dangerous enough to be OFF by
default:

- ``web-curl.md``   — external web access through the curl-style
  ``web_request`` tool (methods, headers, auth, JSON bodies). Requires
  ``web_access`` != off (danger zone).
- ``web-browser.md`` — browsing/automation through the ``browser_run``
  tool (vercel-labs/agent-browser). Requires ``allow_browser`` (danger
  zone).

Only ACTIVE skills (their danger-zone switch is on) are rendered into
the system prompt (``render_skills_section``); the tool itself is
registered alongside the same switch, so a skill without its tool — or
a tool without its skill — never happens.

Adding a skill: drop a ``<name>.md`` here. It shows up in
``skill_catalog()`` for the admin UI and activates when its ``requires``
condition is met.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib import resources
from typing import Any

#: Skill requirement keys → danger-zone predicate.
REQUIRES_WEB = "web"
REQUIRES_BROWSER = "browser"


@dataclass(frozen=True, slots=True)
class SkillSpec:
    """One instruction pack (markdown) with its activation condition."""

    name: str
    title: str
    description: str
    requires: str  # "" | REQUIRES_WEB | REQUIRES_BROWSER
    markdown: str


_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?", re.DOTALL)


def _parse_skill(path: Any) -> SkillSpec | None:
    """Parse one ``<name>.md`` (frontmatter + body)."""
    raw = path.read_text(encoding="utf-8")
    match = _FRONTMATTER_RE.match(raw)
    meta: dict[str, str] = {}
    body = raw
    if match:
        for line in match.group(1).splitlines():
            if ":" in line:
                key, _, value = line.partition(":")
                meta[key.strip()] = value.strip()
        body = raw[match.end():]
    name = meta.get("name") or path.name.removesuffix(".md")
    if not name:
        return None
    return SkillSpec(
        name=name,
        title=meta.get("title") or name,
        description=meta.get("description") or "",
        requires=meta.get("requires") or "",
        markdown=body.strip(),
    )


def _skill_requirements() -> dict[str, bool]:
    """Which requirement keys are currently satisfied (danger zone view)."""
    from app.domain.bots.agent.danger import load_danger_config

    danger = load_danger_config()
    return {
        REQUIRES_WEB: danger.web_enabled,
        REQUIRES_BROWSER: danger.allow_browser,
    }


def active_skills() -> list[SkillSpec]:
    """Skills whose danger-zone switch is currently ON (DB-config aware).

    Callers with an open session should pass the resolved config via
    :func:`active_skills_for` instead — this env-only variant is for
    catalog displays.
    """
    return active_skills_for(_skill_requirements())


def active_skills_for(requirements: dict[str, bool]) -> list[SkillSpec]:
    """Filter the catalog by a requirement→bool map."""
    return [skill for skill in skill_catalog() if requirements.get(skill.requires, not skill.requires)]


def skill_catalog() -> list[SkillSpec]:
    """Every installed skill (active or not) — admin UI listing."""
    skills: list[SkillSpec] = []
    try:
        files = sorted(resources.files(__package__).glob("*.md"), key=lambda p: p.name)
    except Exception:  # noqa: BLE001 — a broken package dir must not kill the app
        return skills
    for path in files:
        try:
            spec = _parse_skill(path)
        except Exception:  # noqa: BLE001 — one bad file must not kill the rest
            continue
        if spec is not None:
            skills.append(spec)
    return skills


def active_skill_names(danger_view: dict[str, Any]) -> list[str]:
    """Skill names active under a masked-settings danger view (UI)."""
    requirements = {
        REQUIRES_WEB: danger_view.get("web_access", "off") != "off",
        REQUIRES_BROWSER: bool(danger_view.get("allow_browser", False)),
    }
    return [skill.name for skill in active_skills_for(requirements)]


def render_skills_section(requirements: dict[str, bool]) -> str:
    """The markdown ``## Skills`` block for the system prompt ("" when none)."""
    skills = active_skills_for(requirements)
    if not skills:
        return ""
    blocks = []
    for skill in skills:
        blocks.append(f"### Skill: {skill.title}\n\n{skill.markdown}")
    header = (
        "## Skills\n\n"
        "Instruction packs for optional capabilities you have RIGHT NOW. "
        "Follow them exactly; they encode the platform's guardrails "
        "(domain rules, size caps, what to do on errors)."
    )
    return header + "\n\n" + "\n\n---\n\n".join(blocks)
