"""Requests carrying a NUL character are refused before reaching Postgres."""

import pytest
from httpx import AsyncClient, Response

from nexctf.model import User

from .test_challenge_canary import _setup


def _assert_refused(resp: Response) -> None:
    assert resp.status_code == 422, resp.text
    assert resp.json()["error_code"] == "REQ-422-NUL"


async def test_nul_in_a_submitted_answer_is_refused(
    user_client: tuple[AsyncClient, User], db_session
) -> None:
    c, user = user_client
    challenge, question = await _setup(db_session, user)

    resp = await c.post(
        f"/challenges/{challenge.id}/{question.id}/submit",
        json={"answer": "NexCTF{\u0000}"},
    )

    _assert_refused(resp)


@pytest.mark.parametrize(
    "content_type", ["application/json", "application/merge-patch+json", None]
)
async def test_nul_in_a_json_body_is_refused(
    http_client: AsyncClient, content_type: str | None
) -> None:
    headers = {"content-type": content_type} if content_type else {}
    resp = await http_client.post(
        "/auth/register",
        content=b'{"username": "a\\u0000b", "password": "x"}',
        headers=headers,
    )
    _assert_refused(resp)


async def test_nul_split_across_chunks_is_refused(http_client: AsyncClient) -> None:
    async def chunks():
        yield b'{"username": "a\\u00'
        yield b'00b", "password": "x"}'

    resp = await http_client.post(
        "/auth/register", content=chunks(), headers={"content-type": "application/json"}
    )
    _assert_refused(resp)


async def test_escaped_backslash_before_u0000_is_plain_text(
    http_client: AsyncClient,
) -> None:
    resp = await http_client.post(
        "/auth/register",
        content=b'{"username": "a\\\\u0000b", "password": "x"}',
        headers={"content-type": "application/json"},
    )
    assert resp.json().get("error_code") != "REQ-422-NUL", resp.text


async def test_nul_in_the_query_string_is_refused(http_client: AsyncClient) -> None:
    _assert_refused(await http_client.get("/scoreboard", params={"q": "a\x00b"}))


async def test_nul_in_the_path_is_refused(http_client: AsyncClient) -> None:
    _assert_refused(await http_client.get("/p/a%00b"))


async def test_nul_in_a_form_body_is_refused(http_client: AsyncClient) -> None:
    resp = await http_client.post(
        "/auth/token", data={"username": "a\x00b", "password": "x"}
    )
    _assert_refused(resp)


async def test_multipart_upload_may_hold_nul_bytes(
    admin_client: tuple[AsyncClient, User],
) -> None:
    c, _ = admin_client
    resp = await c.post(
        "/admin/file",
        data={"name": "binary"},
        files={"upload": ("blob.bin", b"\x00\x01\x00", "application/octet-stream")},
    )
    assert resp.status_code == 201, resp.text
