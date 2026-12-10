"""Tests for /admin/team CRUD endpoints."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from nexctf.model import ChallengeFeedback, ScoreAdjustment, Team, User
from nexctf.model.question import Question
from nexctf.plugins.builtin.challenge.standard.model import StandardChallenge

from ..base import (
    NULL_UUID,
    CreateGuardMixin,
    DeleteGuardMixin,
    GetItemGuardMixin,
    ListGuardMixin,
    UpdateGuardMixin,
    custom_field_values,
    define_custom_field,
)


class TestListTeams(ListGuardMixin):
    PREFIX = "/admin/team"

    async def test_list_empty(self, admin_client: tuple[AsyncClient, User]) -> None:
        c, _ = admin_client
        resp = await c.get(self.PREFIX)
        assert resp.status_code == 200
        body = resp.json()
        assert body["pagination"]["total_count"] == 0
        assert body["data"] == []

    async def test_list_with_items(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_team: list[Team],
    ) -> None:
        c, _ = admin_client
        resp = await c.get(self.PREFIX)
        assert resp.status_code == 200
        assert resp.json()["pagination"]["total_count"] == len(fixture_team)


class TestCreateTeam(CreateGuardMixin):
    PREFIX = "/admin/team"

    async def test_create_success(self, admin_client: tuple[AsyncClient, User]) -> None:
        c, _ = admin_client
        resp = await c.post(self.PREFIX, json={"name": "alpha"})
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["name"] == "alpha"
        assert "id" in data

    async def test_create_duplicate_name(
        self, admin_client: tuple[AsyncClient, User]
    ) -> None:
        c, _ = admin_client
        assert (await c.post(self.PREFIX, json={"name": "dup"})).status_code == 200
        resp = await c.post(self.PREFIX, json={"name": "dup"})
        assert resp.status_code == 409

    async def test_create_with_custom_fields(
        self, admin_client: tuple[AsyncClient, User]
    ) -> None:
        """Values sent on create land in the same transaction as the team."""
        c, _ = admin_client
        definition_id = await define_custom_field(c, "school", "team")

        resp = await c.post(
            self.PREFIX,
            json={"name": "cf-team", "custom_fields": {definition_id: "MIT"}},
        )
        assert resp.status_code == 200

        url = f"{self.PREFIX}/{resp.json()['data']['id']}/detail"
        assert await custom_field_values(c, url) == {definition_id: "MIT"}

    async def test_create_missing_name(
        self, admin_client: tuple[AsyncClient, User]
    ) -> None:
        c, _ = admin_client
        resp = await c.post(self.PREFIX, json={})
        assert resp.status_code == 422


class TestGetTeam(GetItemGuardMixin):
    PREFIX = "/admin/team"

    async def test_get_success(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_team: list[Team],
    ) -> None:
        c, _ = admin_client
        t = fixture_team[0]
        resp = await c.get(f"{self.PREFIX}/{t.id}")
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["name"] == t.name
        assert data["id"] == str(t.id)

    async def test_get_not_found(self, admin_client: tuple[AsyncClient, User]) -> None:
        c, _ = admin_client
        resp = await c.get(f"{self.PREFIX}/{NULL_UUID}")
        assert resp.status_code == 404


class TestGetTeamDetail:
    PREFIX = "/admin/team"

    async def test_detail_empty_team(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_team: list[Team],
    ) -> None:
        # fixture_team only — no users inserted, so team has no members
        c, _ = admin_client
        t = fixture_team[0]
        resp = await c.get(f"{self.PREFIX}/{t.id}/detail")
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["name"] == t.name
        assert data["users"] == []

    async def test_detail_with_members(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_team: list[Team],
        fixture_user_members: list[User],
        db_session: AsyncSession,
    ) -> None:
        c, _ = admin_client
        t = fixture_team[0]
        t_id = (
            t.id
        )  # capture before expire() to avoid MissingGreenlet on sync attr access
        db_session.expire(t)
        resp = await c.get(f"{self.PREFIX}/{t_id}/detail")
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert len(data["users"]) == len(fixture_user_members)

    async def test_detail_not_found(
        self, admin_client: tuple[AsyncClient, User]
    ) -> None:
        c, _ = admin_client
        resp = await c.get(f"{self.PREFIX}/{NULL_UUID}/detail")
        assert resp.status_code == 404


class TestTeamRelatedListings:
    PREFIX = "/admin/team"

    async def test_only_this_teams_rows(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_team: list[Team],
        db_session: AsyncSession,
    ) -> None:
        c, admin = admin_client
        mine, other = fixture_team[0], Team(name="other")
        mine_id = mine.id
        db_session.add(other)
        await db_session.flush()

        ch = StandardChallenge(title="Feedback Filter Test")
        db_session.add(ch)
        await db_session.flush()
        db_session.add(Question(label="Q1", points=1, challenge_id=ch.id))
        db_session.add_all(
            [
                ChallengeFeedback(team_id=mine_id, challenge_id=ch.id, rating=5),
                ChallengeFeedback(team_id=other.id, challenge_id=ch.id, rating=1),
                ScoreAdjustment(
                    team_id=mine_id, amount=10, reason="mine", created_by_id=admin.id
                ),
                ScoreAdjustment(
                    team_id=other.id, amount=-5, reason="other", created_by_id=admin.id
                ),
            ]
        )
        await db_session.flush()

        resp = await c.get(f"{self.PREFIX}/{mine_id}/feedback")
        assert resp.status_code == 200
        assert [fb["rating"] for fb in resp.json()["data"]] == [5]

        resp = await c.get(f"{self.PREFIX}/{mine_id}/score-adjustments")
        assert resp.status_code == 200
        assert [adj["reason"] for adj in resp.json()["data"]] == ["mine"]


class TestGetTeamScore:
    PREFIX = "/admin/team"

    async def test_score_breakdown(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_team: list[Team],
    ) -> None:
        c, _ = admin_client
        t = fixture_team[0]
        resp = await c.get(f"{self.PREFIX}/{t.id}/score")
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["team_name"] == t.name
        assert data["total"] == 0
        assert data["adjustments"] == []

    async def test_score_not_found(
        self, admin_client: tuple[AsyncClient, User]
    ) -> None:
        c, _ = admin_client
        resp = await c.get(f"{self.PREFIX}/{NULL_UUID}/score")
        assert resp.status_code == 404


class TestUpdateTeam(UpdateGuardMixin):
    PREFIX = "/admin/team"

    async def test_update_name(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_team: list[Team],
    ) -> None:
        c, _ = admin_client
        t = fixture_team[0]
        resp = await c.put(
            f"{self.PREFIX}/{t.id}",
            json={"id": str(t.id), "name": "new-name"},
        )
        assert resp.status_code == 200
        assert resp.json()["data"]["name"] == "new-name"

    async def test_update_keeps_a_name_stored_before_normalisation(
        self,
        admin_client: tuple[AsyncClient, User],
        db_session: AsyncSession,
        fixture_team: list[Team],
    ) -> None:
        """The edit form resends the name, so an old one must not block the save."""
        c, _ = admin_client
        t = fixture_team[0]
        t.name = "old\u200bname"
        await db_session.flush()

        resp = await c.put(
            f"{self.PREFIX}/{t.id}",
            json={"id": str(t.id), "name": t.name, "country": "FR"},
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["data"]["country"] == "FR"

    async def test_a_legacy_long_name_survives_other_edits(
        self,
        admin_client: tuple[AsyncClient, User],
        db_session: AsyncSession,
        fixture_team: list[Team],
    ) -> None:
        c, _ = admin_client
        t = fixture_team[0]
        t.name = "x" * 80
        await db_session.flush()

        resp = await c.put(
            f"{self.PREFIX}/{t.id}",
            json={"id": str(t.id), "name": t.name, "country": "FR"},
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["data"]["name"] == "x" * 80

    async def test_a_changed_name_keeps_the_name_rules(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_team: list[Team],
    ) -> None:
        c, _ = admin_client
        t = fixture_team[0]
        for name in ("y" * 65, "team\u200b"):
            resp = await c.put(
                f"{self.PREFIX}/{t.id}", json={"id": str(t.id), "name": name}
            )
            assert resp.status_code == 422
            assert resp.json()["data"]["errors"][0]["field"] == "name"

    async def test_a_missing_team_is_a_404_whatever_the_name(
        self, admin_client: tuple[AsyncClient, User]
    ) -> None:
        c, _ = admin_client
        resp = await c.put(
            f"{self.PREFIX}/{NULL_UUID}", json={"id": NULL_UUID, "name": "y" * 65}
        )
        assert resp.status_code == 404

    async def test_update_duplicate_name(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_team: list[Team],
    ) -> None:
        """The unique index rejects the rename as a 409, not an unhandled 500."""
        c, _ = admin_client
        target = fixture_team[0]
        assert (await c.post(self.PREFIX, json={"name": "taken"})).status_code == 200

        resp = await c.put(
            f"{self.PREFIX}/{target.id}",
            json={"id": str(target.id), "name": "taken"},
        )
        assert resp.status_code == 409

    async def test_update_not_found(
        self, admin_client: tuple[AsyncClient, User]
    ) -> None:
        c, _ = admin_client
        resp = await c.put(
            f"{self.PREFIX}/{NULL_UUID}", json={"id": NULL_UUID, "name": "x"}
        )
        assert resp.status_code == 404

    async def test_update_replaces_custom_fields(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_team: list[Team],
    ) -> None:
        """Admins write every definition, self-editable or not, in one request."""
        c, _ = admin_client
        t = fixture_team[0]
        school = await define_custom_field(c, "school", "team", is_self_editable=False)
        city = await define_custom_field(c, "city", "team")
        url = f"{self.PREFIX}/{t.id}"
        body = {"id": str(t.id), "custom_fields": {school: "MIT", city: "Boston"}}
        assert (await c.put(url, json=body)).status_code == 200

        body = {"id": str(t.id), "custom_fields": {school: "CMU", city: ""}}
        assert (await c.put(url, json=body)).status_code == 200
        assert await custom_field_values(c, f"{url}/detail") == {school: "CMU"}

    async def test_update_without_custom_fields_keeps_them(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_team: list[Team],
    ) -> None:
        c, _ = admin_client
        t = fixture_team[0]
        school = await define_custom_field(c, "school", "team")
        url = f"{self.PREFIX}/{t.id}"
        body = {"id": str(t.id), "custom_fields": {school: "MIT"}}
        assert (await c.put(url, json=body)).status_code == 200

        resp = await c.put(url, json={"id": str(t.id), "name": "renamed"})
        assert resp.status_code == 200
        assert await custom_field_values(c, f"{url}/detail") == {school: "MIT"}


class TestDeleteTeam(DeleteGuardMixin):
    PREFIX = "/admin/team"

    async def test_delete_success(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_team: list[Team],
    ) -> None:
        # fixture_team only — no users reference this team, safe to delete
        c, _ = admin_client
        t = fixture_team[0]
        resp = await c.delete(f"{self.PREFIX}/{t.id}")
        assert resp.status_code == 200

        resp2 = await c.get(f"{self.PREFIX}/{t.id}")
        assert resp2.status_code == 404

    async def test_delete_not_found(
        self, admin_client: tuple[AsyncClient, User]
    ) -> None:
        c, _ = admin_client
        resp = await c.delete(f"{self.PREFIX}/{NULL_UUID}")
        assert resp.status_code == 200  # delete is idempotent


class TestTeamScopedFacets:
    PREFIX = "/admin/team"

    async def test_scoped_lists_drop_the_team_facet(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_team: list[Team],
    ) -> None:
        c, _ = admin_client
        t = fixture_team[0]
        for path in ("submissions", "feedback", "score-adjustments"):
            resp = await c.get(f"{self.PREFIX}/{t.id}/{path}")
            assert resp.status_code == 200, path
            facets = resp.json()["filter_attributes"]
            assert "team__name" not in facets, path
            assert facets, path
