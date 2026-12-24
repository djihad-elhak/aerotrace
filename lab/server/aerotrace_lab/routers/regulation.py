from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from ..deps import CurrentUser
from ..regulations import regulations

router = APIRouter(prefix="/api/regulations", tags=["regulations"])


@router.get("/parts")
def parts(_: CurrentUser) -> list[dict]:
    return regulations().parts()


@router.get("/search")
def search(
    _: CurrentUser, q: Annotated[str, Query(min_length=2, max_length=300)], part: int | None = None
) -> list[dict]:
    return regulations().search(q, part)


@router.get("/sections/{section_id}")
def section(_: CurrentUser, section_id: str) -> dict:
    try:
        return regulations().section(section_id)
    except KeyError as e:
        raise HTTPException(404, "This section is not in the indexed regulations.") from e


@router.get("/impact")
def impact(_: CurrentUser, citation: Annotated[str, Query(max_length=60)]) -> dict:
    try:
        return regulations().impact.analyze(citation)
    except ValueError as e:
        raise HTTPException(422, "Enter a paragraph such as 25.1309(b).") from e
    except KeyError as e:
        raise HTTPException(404, str(e.args[0])) from e
