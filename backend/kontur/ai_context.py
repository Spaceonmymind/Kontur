"""Owner-scoped context preparation for local use by future workflows."""

from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field
from .auth import StrictModel, current

from .documents import context_provider, ready
from .projects import project


def document_context(conn, owner, project_id, document_id, version, cursor, budget, *, require_scan=False):
    if not 1 <= budget <= 2000:
        raise ValueError("context budget")
    project(conn, project_id, owner)
    run = ready(conn, project_id, document_id, version, require_scan=require_scan)
    page = context_provider(conn, run, cursor, 10, budget)
    return {
        "classification": "UNTRUSTED_PROJECT_DATA",
        "external_transfer": False,
        "document_id": str(document_id),
        "version": version,
        "fragments": [fragment.model_dump(mode="json") for fragment in page.items],
        "next_cursor": page.next_cursor,
    }


router = APIRouter(prefix="/api/v1/projects/{project_id}/ai", tags=["ai-context"])


class FragmentSelection(StrictModel):
    document_id: UUID
    version: int = Field(ge=1)
    cursor: int = Field(ge=0)
    fragment_id: UUID


class Selection(StrictModel):
    fragments: list[FragmentSelection] = Field(min_length=1, max_length=10)
    budget: int = Field(2000, ge=1, le=2000)


@router.post("/context")
def prepare(project_id: UUID, data: Selection, request: Request, actor=Depends(current)):
    output = []
    remaining = data.budget
    with request.app.state.engine.connect() as conn:
        for item in data.fragments:
            if remaining < 1:
                raise HTTPException(413)
            page = document_context(
                conn,
                actor["id"],
                project_id,
                item.document_id,
                item.version,
                item.cursor,
                remaining,
                require_scan=request.app.state.settings.document_scan_required,
            )
            fragment = next(
                (f for f in page["fragments"] if f["id"] == str(item.fragment_id)), None
            )
            if fragment is None:
                raise HTTPException(404)
            remaining -= len(fragment["body"]) + len(fragment["heading"] or "")
            output.append(dict(document_id=str(item.document_id), version=item.version, **fragment))
    return dict(classification="UNTRUSTED_PROJECT_DATA", external_transfer=False, fragments=output)
