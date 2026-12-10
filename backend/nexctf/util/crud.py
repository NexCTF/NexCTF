"""CRUD base shared by every model's CRUD class."""

from typing import Any

from fastapi_toolsets.crud import AsyncCrud
from fastapi_toolsets.crud.search import facet_keys
from fastapi_toolsets.types import FacetFieldType, ModelType
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession


def _without_id(obj: BaseModel) -> BaseModel:
    """A copy of *obj* whose ``id`` counts as unset, so an update skips it."""
    if "id" not in obj.model_fields_set:
        return obj
    copy = obj.model_copy()
    copy.__pydantic_fields_set__.discard("id")
    return copy


class Crud(AsyncCrud[ModelType]):
    """``AsyncCrud`` whose updates never rewrite the primary key."""

    @classmethod
    def facets_without(cls, *excluded: FacetFieldType) -> list[FacetFieldType]:
        """The class facets minus *excluded*, for a list already scoped to one."""
        fields = list(cls.facet_fields or ())
        dropped = set(facet_keys(excluded))
        return [f for f, k in zip(fields, facet_keys(fields)) if k not in dropped]

    @classmethod
    async def update(
        cls,
        session: AsyncSession,
        obj: BaseModel,
        filters: list[Any],
        *,
        exclude_unset: bool = True,
        exclude_none: bool = False,
        with_for_update: Any = False,
        schema: type[BaseModel] | None = None,
    ) -> Any:
        return await super().update(
            session,
            _without_id(obj),
            filters,
            exclude_unset=exclude_unset,
            exclude_none=exclude_none,
            with_for_update=with_for_update,
            schema=schema,
        )
