"""Topic template endpoints (part of TopicController)."""

from __future__ import annotations

from typing import Annotated

from litestar import get
from litestar.exceptions import HTTPException
from litestar.params import Parameter

from app.domain.topics.templates import TEMPLATES


class TopicTemplateEndpoints:
    """Template endpoints, mixed into :class:`TopicController`."""

    @get(operation_id="ListTemplates", path="/api/topic-templates")
    async def list_templates(self) -> list[dict]:
        """List all topic templates with full details."""
        return [
            {
                "type": type_key,
                "name": tmpl["name"],
                "emoji": tmpl["emoji"],
                "subject_prefix": tmpl["subject_prefix"],
                "description": tmpl.get("description", ""),
            }
            for type_key, tmpl in TEMPLATES.items()
        ]

    @get(operation_id="GetTemplate", path="/api/topic-templates/{type:str}")
    async def get_template(self, type: Annotated[str, Parameter(title="Template type")]) -> dict:  # noqa: A002 - the path variable is named `type` in the URL contract
        """Get a specific topic template by type."""
        template = TEMPLATES.get(type.lower())
        if not template:
            raise HTTPException(
                status_code=404,
                detail=f"Template '{type}' not found. Available: {', '.join(TEMPLATES.keys())}",
            )
        return template
