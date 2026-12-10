"""Every crud facet is reported, and filtering on it builds a valid query."""

import uuid
from typing import Any

import pytest
from fastapi_toolsets.crud import AsyncCrud
from fastapi_toolsets.crud.search import facet_keys
from fastapi_toolsets.types import FacetFieldType
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Boolean, Enum, Integer, Uuid
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_crud_order_fields import CRUDS


class _Empty(BaseModel):
    model_config = ConfigDict(from_attributes=True)


FACETED = [c for c in CRUDS if c.facet_fields]
FACET_KEYS = [
    pytest.param(c, f, key, id=f"{c.__name__}-{key}")
    for c in FACETED
    for f, key in zip(c.facet_fields or (), facet_keys(c.facet_fields or ()))
]


def _sample_value(field: FacetFieldType) -> Any:
    """A value the facet column accepts, so the filter is actually applied."""
    col_type = (field[-1] if isinstance(field, tuple) else field).type
    if isinstance(col_type, Boolean):
        return "true"
    if isinstance(col_type, Enum):
        return col_type.enums[0]
    if isinstance(col_type, Integer):
        return "1"
    if isinstance(col_type, Uuid):
        return str(uuid.uuid4())
    return "__none__"


@pytest.mark.parametrize("crud_cls", FACETED, ids=lambda c: c.__name__)
async def test_facets_are_reported(
    db_session: AsyncSession, crud_cls: type[AsyncCrud]
) -> None:
    page = await crud_cls.offset_paginate(db_session, schema=_Empty)
    expected = set(facet_keys(crud_cls.facet_fields or ()))
    assert expected <= set(page.filter_attributes or {})


@pytest.mark.parametrize(("crud_cls", "field", "key"), FACET_KEYS)
async def test_facet_filter_builds_valid_query(
    db_session: AsyncSession,
    crud_cls: type[AsyncCrud],
    field: FacetFieldType,
    key: str,
) -> None:
    await crud_cls.offset_paginate(
        db_session, schema=_Empty, filter_by={key: [_sample_value(field)]}
    )


@pytest.mark.parametrize("crud_cls", FACETED, ids=lambda c: c.__name__)
async def test_all_facet_filters_combine(
    db_session: AsyncSession, crud_cls: type[AsyncCrud]
) -> None:
    fields = crud_cls.facet_fields or ()
    filter_by = {k: [_sample_value(f)] for f, k in zip(fields, facet_keys(fields))}
    await crud_cls.offset_paginate(db_session, schema=_Empty, filter_by=filter_by)
