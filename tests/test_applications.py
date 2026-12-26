import csv
import io
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.applications.models import Application, ApplicationStatus, Event


async def _create_application(
    client: AsyncClient,
    headers: dict[str, str],
    **overrides: object,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "company": "Acme Corp",
        "role": "Backend Engineer",
        "salary_range": "$120k-$150k",
        "note": "Applied via referral",
        "url": "https://example.com/jobs/123",
    }
    payload.update(overrides)
    response = await client.post("/applications", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def test_health_endpoint(client: AsyncClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize(
    ("method", "path", "json_body"),
    [
        ("GET", "/auth/me", None),
        ("POST", "/auth/logout", None),
        (
            "POST",
            "/auth/change-password",
            {"current_password": "OldPassword1!", "new_password": "NewPassword1!"},
        ),
        ("GET", "/applications", None),
        ("GET", "/applications/export", None),
        ("POST", "/applications", {"company": "Acme", "role": "SWE"}),
        ("GET", f"/applications/{uuid.uuid4()}", None),
        ("PUT", f"/applications/{uuid.uuid4()}", {"company": "Acme", "role": "SWE"}),
        ("DELETE", f"/applications/{uuid.uuid4()}", None),
        ("PATCH", f"/applications/{uuid.uuid4()}/status", {"status": "interview"}),
        ("POST", f"/applications/{uuid.uuid4()}/events", {"type": "interview", "note": "hi"}),
        ("GET", f"/applications/{uuid.uuid4()}/events", None),
        ("GET", "/stats/summary", None),
    ],
)
async def test_protected_endpoints_require_auth(
    client: AsyncClient,
    method: str,
    path: str,
    json_body: dict[str, object] | None,
) -> None:
    response = await client.request(method, path, json=json_body)
    assert response.status_code == 401


async def test_crud_lifecycle_and_put_cannot_change_status(
    client: AsyncClient,
    auth_headers: dict[str, str],
) -> None:
    today = datetime.now(UTC).date().isoformat()
    created = await _create_application(
        client,
        auth_headers,
        company="  Acme Corp  ",
        role="  Platform Engineer  ",
    )
    app_id = created["id"]
    assert created["company"] == "Acme Corp"
    assert created["role"] == "Platform Engineer"
    assert created["status"] == "applied"
    assert created["applied_at"] == today
    assert created["url"] == "https://example.com/jobs/123"

    get_resp = await client.get(f"/applications/{app_id}", headers=auth_headers)
    assert get_resp.status_code == 200
    assert get_resp.json()["id"] == app_id

    explicit_date = (datetime.now(UTC).date() - timedelta(days=3)).isoformat()
    put_with_status = await client.put(
        f"/applications/{app_id}",
        headers=auth_headers,
        json={
            "company": "Acme International",
            "role": "Senior Platform Engineer",
            "status": "offer",
        },
    )
    assert put_with_status.status_code == 422

    put_resp = await client.put(
        f"/applications/{app_id}",
        headers=auth_headers,
        json={
            "company": "Acme International",
            "role": "Senior Platform Engineer",
            "applied_at": explicit_date,
            "salary_range": "$150k-$180k",
            "note": "Updated note",
            "url": "",
        },
    )
    assert put_resp.status_code == 200
    updated = put_resp.json()
    assert updated["company"] == "Acme International"
    assert updated["role"] == "Senior Platform Engineer"
    assert updated["status"] == "applied"
    assert updated["applied_at"] == explicit_date
    assert updated["salary_range"] == "$150k-$180k"
    assert updated["note"] == "Updated note"
    assert updated["url"] is None

    # PUT without applied_at keeps existing applied_at
    put_keep_date = await client.put(
        f"/applications/{app_id}",
        headers=auth_headers,
        json={"company": "Acme International", "role": "Staff Engineer"},
    )
    assert put_keep_date.status_code == 200
    assert put_keep_date.json()["applied_at"] == explicit_date
    assert put_keep_date.json()["status"] == "applied"

    delete_resp = await client.delete(f"/applications/{app_id}", headers=auth_headers)
    assert delete_resp.status_code == 204
    assert delete_resp.content == b""

    after_delete = await client.get(f"/applications/{app_id}", headers=auth_headers)
    assert after_delete.status_code == 404


@pytest.mark.parametrize(
    "payload",
    [
        {"company": "", "role": "SWE"},
        {"company": "   ", "role": "SWE"},
        {"company": "Acme", "role": ""},
        {"company": "Acme", "role": "   "},
        {"company": "Acme", "role": "SWE", "url": "not-a-url"},
        {"company": "Acme", "role": "SWE", "url": "ftp://example.com/job"},
    ],
)
async def test_application_validation_errors(
    client: AsyncClient,
    auth_headers: dict[str, str],
    payload: dict[str, object],
) -> None:
    response = await client.post("/applications", json=payload, headers=auth_headers)
    assert response.status_code == 422


async def test_blank_url_normalized_to_none(
    client: AsyncClient,
    auth_headers: dict[str, str],
) -> None:
    created = await _create_application(client, auth_headers, url="   ")
    assert created["url"] is None


async def test_nonexistent_uuid_returns_404(
    client: AsyncClient,
    auth_headers: dict[str, str],
) -> None:
    missing_id = uuid.uuid4()
    assert (
        await client.get(f"/applications/{missing_id}", headers=auth_headers)
    ).status_code == 404
    assert (
        await client.put(
            f"/applications/{missing_id}",
            json={"company": "Acme", "role": "SWE"},
            headers=auth_headers,
        )
    ).status_code == 404
    assert (
        await client.delete(f"/applications/{missing_id}", headers=auth_headers)
    ).status_code == 404
    assert (
        await client.patch(
            f"/applications/{missing_id}/status",
            json={"status": "interview"},
            headers=auth_headers,
        )
    ).status_code == 404
    assert (
        await client.post(
            f"/applications/{missing_id}/events",
            json={"type": "interview", "note": "Note"},
            headers=auth_headers,
        )
    ).status_code == 404
    assert (
        await client.get(f"/applications/{missing_id}/events", headers=auth_headers)
    ).status_code == 404


async def test_pagination_and_filtering(
    client: AsyncClient,
    auth_headers: dict[str, str],
) -> None:
    today = datetime.now(UTC).date()
    d_old = (today - timedelta(days=10)).isoformat()
    d_mid = (today - timedelta(days=5)).isoformat()
    d_recent = (today - timedelta(days=1)).isoformat()

    app1 = await _create_application(client, auth_headers, company="Alpha Tech", applied_at=d_old)
    app2 = await _create_application(client, auth_headers, company="Beta_Labs", applied_at=d_mid)
    app3 = await _create_application(client, auth_headers, company="100% Hiring", applied_at=d_mid)
    app4 = await _create_application(
        client, auth_headers, company="alpha cloud", applied_at=d_recent
    )

    patch_resp = await client.patch(
        f"/applications/{app4['id']}/status",
        json={"status": "interview"},
        headers=auth_headers,
    )
    assert patch_resp.status_code == 200

    # Status filter
    by_status = await client.get("/applications?status=interview", headers=auth_headers)
    assert by_status.status_code == 200
    assert by_status.json()["total"] == 1
    assert [item["id"] for item in by_status.json()["items"]] == [app4["id"]]

    # Case-insensitive substring filter
    by_company = await client.get("/applications?company=ALPHA", headers=auth_headers)
    assert by_company.status_code == 200
    assert by_company.json()["total"] == 2
    assert [item["id"] for item in by_company.json()["items"]] == [app4["id"], app1["id"]]

    # Literal escaping for '%' and '_'
    by_percent = await client.get("/applications", params={"company": "%"}, headers=auth_headers)
    assert by_percent.status_code == 200
    assert by_percent.json()["total"] == 1
    assert [item["id"] for item in by_percent.json()["items"]] == [app3["id"]]

    by_underscore = await client.get("/applications", params={"company": "_"}, headers=auth_headers)
    assert by_underscore.status_code == 200
    assert by_underscore.json()["total"] == 1
    assert [item["id"] for item in by_underscore.json()["items"]] == [app2["id"]]

    # Whitespace-only company filter is ignored
    blank_company = await client.get(
        "/applications", params={"company": "   "}, headers=auth_headers
    )
    assert blank_company.status_code == 200
    assert blank_company.json()["total"] == 4

    # Date range filter
    by_dates = await client.get(
        "/applications",
        params={"date_from": d_mid, "date_to": d_mid},
        headers=auth_headers,
    )
    assert by_dates.status_code == 200
    assert by_dates.json()["total"] == 2
    assert {item["id"] for item in by_dates.json()["items"]} == {app2["id"], app3["id"]}

    # Pagination
    page1 = await client.get("/applications?page=1&page_size=2", headers=auth_headers)
    assert page1.status_code == 200
    p1_data = page1.json()
    assert p1_data["total"] == 4
    assert p1_data["page"] == 1
    assert p1_data["page_size"] == 2
    assert len(p1_data["items"]) == 2

    page2 = await client.get("/applications?page=2&page_size=2", headers=auth_headers)
    assert page2.status_code == 200
    p2_data = page2.json()
    assert p2_data["total"] == 4
    assert len(p2_data["items"]) == 2
    assert {i["id"] for i in p1_data["items"]}.isdisjoint({i["id"] for i in p2_data["items"]})

    # Invalid pagination bounds
    assert (await client.get("/applications?page=0", headers=auth_headers)).status_code == 422
    assert (
        await client.get("/applications?page_size=101", headers=auth_headers)
    ).status_code == 422


async def test_valid_status_transitions_full_path(
    client: AsyncClient,
    auth_headers: dict[str, str],
) -> None:
    app_data = await _create_application(client, auth_headers)
    app_id = app_data["id"]

    for next_status in ("interview", "technical", "offer", "rejected"):
        resp = await client.patch(
            f"/applications/{app_id}/status",
            json={"status": next_status, "note": f"Moved to {next_status}"},
            headers=auth_headers,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == next_status


@pytest.mark.parametrize(
    ("setup_path", "invalid_target"),
    [
        ([], "applied"),
        ([], "accepted"),
        (["interview", "technical", "offer"], "interview"),
        (["interview", "technical", "offer", "accepted"], "rejected"),
        (["withdrawn"], "interview"),
        (["withdrawn"], "offer"),
        (["ghosted"], "applied"),
        (["rejected"], "rejected"),
    ],
)
async def test_invalid_transitions_return_400(
    client: AsyncClient,
    auth_headers: dict[str, str],
    setup_path: list[str],
    invalid_target: str,
) -> None:
    app_data = await _create_application(client, auth_headers)
    app_id = app_data["id"]
    for step in setup_path:
        resp = await client.patch(
            f"/applications/{app_id}/status",
            json={"status": step},
            headers=auth_headers,
        )
        assert resp.status_code == 200

    bad = await client.patch(
        f"/applications/{app_id}/status",
        json={"status": invalid_target},
        headers=auth_headers,
    )
    assert bad.status_code == 400
    assert "Invalid status transition" in bad.json()["detail"]


@pytest.mark.parametrize(
    ("setup_path", "recovery_target"),
    [
        (["ghosted"], "interview"),
        (["rejected"], "applied"),
        (["rejected"], "interview"),
        (["withdrawn"], "applied"),
        (["offer"], "accepted"),
        (["offer", "accepted"], "offer"),
        (["offer", "accepted"], "withdrawn"),
    ],
)
async def test_recovery_and_accepted_withdrawn_transitions(
    client: AsyncClient,
    auth_headers: dict[str, str],
    setup_path: list[str],
    recovery_target: str,
) -> None:
    app_data = await _create_application(client, auth_headers)
    app_id = app_data["id"]
    for step in setup_path:
        resp = await client.patch(
            f"/applications/{app_id}/status",
            json={"status": step},
            headers=auth_headers,
        )
        assert resp.status_code == 200, resp.text

    ok = await client.patch(
        f"/applications/{app_id}/status",
        json={"status": recovery_target, "note": f"Transitioned to {recovery_target}"},
        headers=auth_headers,
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == recovery_target


async def test_auto_events_manual_events_ordering_and_cascade_delete(
    client: AsyncClient,
    auth_headers: dict[str, str],
    db_session: AsyncSession,
) -> None:
    # Auto-event uses default note when payload.note is None
    created = await _create_application(client, auth_headers, note=None)
    app_id = created["id"]
    app_uuid = uuid.UUID(str(app_id))

    events_after_create = await client.get(f"/applications/{app_id}/events", headers=auth_headers)
    assert events_after_create.status_code == 200
    assert len(events_after_create.json()) == 1
    assert events_after_create.json()[0]["type"] == "applied"
    assert events_after_create.json()[0]["note"] == "Application submitted"

    # Auto-event created by status patch
    patch_resp = await client.patch(
        f"/applications/{app_id}/status",
        json={"status": "interview", "note": "Recruiter phone screen"},
        headers=auth_headers,
    )
    assert patch_resp.status_code == 200

    # Manual event
    manual_resp = await client.post(
        f"/applications/{app_id}/events",
        json={"type": "interview", "note": "Follow-up email sent"},
        headers=auth_headers,
    )
    assert manual_resp.status_code == 201
    manual_event = manual_resp.json()
    assert manual_event["application_id"] == app_id
    assert manual_event["type"] == "interview"
    assert manual_event["note"] == "Follow-up email sent"

    # Assign deterministic timestamps so newest-first ordering test is never flaky
    rows = (
        (await db_session.execute(select(Event).where(Event.application_id == app_uuid)))
        .scalars()
        .all()
    )
    assert len(rows) == 3
    by_note = {row.note: row for row in rows}
    base_time = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
    by_note["Application submitted"].created_at = base_time
    by_note["Recruiter phone screen"].created_at = base_time + timedelta(hours=1)
    by_note["Follow-up email sent"].created_at = base_time + timedelta(hours=2)
    await db_session.commit()

    list_resp = await client.get(f"/applications/{app_id}/events", headers=auth_headers)
    assert list_resp.status_code == 200
    listed_notes = [event["note"] for event in list_resp.json()]
    assert listed_notes == [
        "Follow-up email sent",
        "Recruiter phone screen",
        "Application submitted",
    ]

    # Delete cascades to events table via foreign key
    delete_resp = await client.delete(f"/applications/{app_id}", headers=auth_headers)
    assert delete_resp.status_code == 204
    db_session.expire_all()
    remaining_events = (
        (await db_session.execute(select(Event).where(Event.application_id == app_uuid)))
        .scalars()
        .all()
    )
    assert remaining_events == []


async def test_user_ownership_isolation(
    client: AsyncClient,
    auth_headers: dict[str, str],
    other_auth_headers: dict[str, str],
) -> None:
    app_a = await _create_application(client, auth_headers, company="Secret Co")
    app_id = app_a["id"]

    assert (
        await client.get(f"/applications/{app_id}", headers=other_auth_headers)
    ).status_code == 404
    assert (
        await client.put(
            f"/applications/{app_id}",
            json={"company": "Hijacked", "role": "CEO"},
            headers=other_auth_headers,
        )
    ).status_code == 404
    assert (
        await client.delete(f"/applications/{app_id}", headers=other_auth_headers)
    ).status_code == 404
    assert (
        await client.patch(
            f"/applications/{app_id}/status",
            json={"status": "rejected"},
            headers=other_auth_headers,
        )
    ).status_code == 404
    assert (
        await client.post(
            f"/applications/{app_id}/events",
            json={"type": "rejected", "note": "Nope"},
            headers=other_auth_headers,
        )
    ).status_code == 404
    assert (
        await client.get(f"/applications/{app_id}/events", headers=other_auth_headers)
    ).status_code == 404

    # User B list and stats exclude User A's application
    list_b = await client.get("/applications", headers=other_auth_headers)
    assert list_b.status_code == 200
    assert list_b.json()["total"] == 0
    assert list_b.json()["items"] == []

    stats_b = await client.get("/stats/summary", headers=other_auth_headers)
    assert stats_b.status_code == 200
    assert stats_b.json()["total"] == 0

    # User A's application remains untouched
    still_a = await client.get(f"/applications/{app_id}", headers=auth_headers)
    assert still_a.status_code == 200
    assert still_a.json()["company"] == "Secret Co"
    assert still_a.json()["status"] == "applied"


async def test_stats_summary_empty_and_populated(
    client: AsyncClient,
    auth_headers: dict[str, str],
    other_auth_headers: dict[str, str],
) -> None:
    today = datetime.now(UTC).date()
    expected_days = [(today - timedelta(days=offset)).isoformat() for offset in range(6, -1, -1)]
    expected_statuses = {member.value for member in ApplicationStatus}

    empty_resp = await client.get("/stats/summary", headers=auth_headers)
    assert empty_resp.status_code == 200
    empty = empty_resp.json()
    assert empty["total"] == 0
    assert set(empty["by_status"].keys()) == expected_statuses
    assert all(count == 0 for count in empty["by_status"].values())
    assert empty["response_rate"] == 0.0
    assert empty["offer_rate"] == 0.0
    assert empty["stale_days_threshold"] == 14
    assert empty["stale_applications"] == []
    assert [entry["date"] for entry in empty["last_7_days"]] == expected_days
    assert all(entry["count"] == 0 for entry in empty["last_7_days"])

    # Populate User A applications across statuses and inside/outside 7-day window
    await _create_application(client, auth_headers, applied_at=today.isoformat())
    a_interview = await _create_application(
        client, auth_headers, applied_at=(today - timedelta(days=2)).isoformat()
    )
    a_offer = await _create_application(
        client, auth_headers, applied_at=(today - timedelta(days=6)).isoformat()
    )
    a_old_rejected = await _create_application(
        client, auth_headers, applied_at=(today - timedelta(days=7)).isoformat()
    )
    a_very_old_ghosted = await _create_application(
        client, auth_headers, applied_at=(today - timedelta(days=30)).isoformat()
    )
    # User B app should not leak into User A stats
    await _create_application(client, other_auth_headers, applied_at=today.isoformat())

    await client.patch(
        f"/applications/{a_interview['id']}/status",
        json={"status": "interview"},
        headers=auth_headers,
    )
    await client.patch(
        f"/applications/{a_offer['id']}/status",
        json={"status": "offer"},
        headers=auth_headers,
    )
    await client.patch(
        f"/applications/{a_old_rejected['id']}/status",
        json={"status": "rejected"},
        headers=auth_headers,
    )
    await client.patch(
        f"/applications/{a_very_old_ghosted['id']}/status",
        json={"status": "ghosted"},
        headers=auth_headers,
    )

    stats_resp = await client.get("/stats/summary", headers=auth_headers)
    assert stats_resp.status_code == 200
    stats = stats_resp.json()
    assert stats["total"] == 5
    assert stats["by_status"] == {
        "applied": 1,
        "interview": 1,
        "technical": 0,
        "offer": 1,
        "accepted": 0,
        "rejected": 1,
        "ghosted": 1,
        "withdrawn": 0,
    }
    assert stats["response_rate"] == 60.0
    assert stats["offer_rate"] == 20.0
    assert stats["stale_days_threshold"] == 14
    assert stats["stale_applications"] == []
    daily = {entry["date"]: entry["count"] for entry in stats["last_7_days"]}
    assert list(daily.keys()) == expected_days
    assert daily[today.isoformat()] == 1
    assert daily[(today - timedelta(days=2)).isoformat()] == 1
    assert daily[(today - timedelta(days=6)).isoformat()] == 1
    assert sum(daily.values()) == 3


async def test_stats_summary_rates_and_stale_applications(
    client: AsyncClient,
    auth_headers: dict[str, str],
    other_auth_headers: dict[str, str],
    db_session: AsyncSession,
) -> None:
    now = datetime.now(UTC)

    stale_applied = await _create_application(client, auth_headers, company="Stale Applied Co")
    stale_interview = await _create_application(client, auth_headers, company="Stale Interview Co")
    mid_age_applied = await _create_application(client, auth_headers, company="Mid Age Co")
    recent_tech = await _create_application(client, auth_headers, company="Recent Tech Co")
    stale_accepted = await _create_application(client, auth_headers, company="Accepted Co")
    stale_rejected = await _create_application(client, auth_headers, company="Rejected Co")
    stale_withdrawn = await _create_application(client, auth_headers, company="Withdrawn Co")
    stale_ghosted = await _create_application(client, auth_headers, company="Ghosted Co")
    other_stale = await _create_application(client, other_auth_headers, company="Other User Co")

    for app_data, target in (
        (stale_interview, "interview"),
        (recent_tech, "technical"),
        (stale_accepted, "offer"),
        (stale_rejected, "rejected"),
        (stale_withdrawn, "withdrawn"),
        (stale_ghosted, "ghosted"),
    ):
        resp = await client.patch(
            f"/applications/{app_data['id']}/status",
            json={"status": target},
            headers=auth_headers,
        )
        assert resp.status_code == 200
    assert (
        await client.patch(
            f"/applications/{stale_accepted['id']}/status",
            json={"status": "accepted"},
            headers=auth_headers,
        )
    ).status_code == 200

    # Set deterministic updated_at timestamps
    ages_days = {
        stale_applied["id"]: 15,
        stale_interview["id"]: 20,
        mid_age_applied["id"]: 9,
        recent_tech["id"]: 2,
        stale_accepted["id"]: 15,
        stale_rejected["id"]: 15,
        stale_withdrawn["id"]: 15,
        stale_ghosted["id"]: 15,
        other_stale["id"]: 20,
    }
    for raw_id, age in ages_days.items():
        row = (
            await db_session.execute(
                select(Application).where(Application.id == uuid.UUID(str(raw_id)))
            )
        ).scalar_one()
        row.updated_at = now - timedelta(days=age)
    await db_session.commit()

    # Default threshold (14 days)
    default_resp = await client.get("/stats/summary", headers=auth_headers)
    assert default_resp.status_code == 200
    data = default_resp.json()
    assert data["total"] == 8
    # responded = interview(1) + technical(1) + offer(0) + accepted(1) + rejected(1) = 4
    assert data["response_rate"] == 50.0
    # offers = offer(0) + accepted(1) = 1
    assert data["offer_rate"] == 12.5
    assert data["stale_days_threshold"] == 14
    stale_items = data["stale_applications"]
    assert [item["company"] for item in stale_items] == [
        "Stale Interview Co",
        "Stale Applied Co",
    ]
    assert stale_items[0]["days_since_update"] == 20
    assert stale_items[1]["days_since_update"] == 15

    # Low threshold must not clamp days_since_update down or hide actual elapsed days
    one_day_resp = await client.get("/stats/summary?stale_days=1", headers=auth_headers)
    assert one_day_resp.status_code == 200
    one_day_by_company = {
        item["company"]: item["days_since_update"]
        for item in one_day_resp.json()["stale_applications"]
    }
    assert one_day_by_company["Stale Interview Co"] == 20
    assert one_day_by_company["Stale Applied Co"] == 15
    assert one_day_by_company["Mid Age Co"] == 9
    assert one_day_by_company["Recent Tech Co"] == 2

    # Custom threshold (?stale_days=7)
    custom_resp = await client.get("/stats/summary?stale_days=7", headers=auth_headers)
    assert custom_resp.status_code == 200
    custom = custom_resp.json()
    assert custom["stale_days_threshold"] == 7
    assert [item["company"] for item in custom["stale_applications"]] == [
        "Stale Interview Co",
        "Stale Applied Co",
        "Mid Age Co",
    ]

    # Bounds validation
    assert (
        await client.get("/stats/summary?stale_days=0", headers=auth_headers)
    ).status_code == 422
    assert (
        await client.get("/stats/summary?stale_days=366", headers=auth_headers)
    ).status_code == 422


async def test_stats_summary_counts_historical_events_after_withdrawn(
    client: AsyncClient,
    auth_headers: dict[str, str],
) -> None:
    created = await _create_application(client, auth_headers, company="History Co")
    app_id = created["id"]

    for next_status in ("interview", "offer", "withdrawn"):
        resp = await client.patch(
            f"/applications/{app_id}/status",
            json={"status": next_status, "note": f"Moved to {next_status}"},
            headers=auth_headers,
        )
        assert resp.status_code == 200, resp.text

    stats_resp = await client.get("/stats/summary", headers=auth_headers)
    assert stats_resp.status_code == 200
    stats = stats_resp.json()
    assert stats["total"] == 1
    assert stats["by_status"]["withdrawn"] == 1
    assert stats["response_rate"] == 100.0
    assert stats["offer_rate"] == 100.0
    assert stats["stale_applications"] == []


async def test_export_applications_csv_filters_isolation_and_formula_neutralization(
    client: AsyncClient,
    auth_headers: dict[str, str],
    other_auth_headers: dict[str, str],
    db_session: AsyncSession,
) -> None:
    today = datetime.now(UTC).date()
    d_old = (today - timedelta(days=10)).isoformat()
    d_recent = today.isoformat()

    formula_app = await _create_application(
        client,
        auth_headers,
        company="=CMD('calc')",
        role="+1+2",
        salary_range="-100",
        note="@SUM(A1:A2)",
        applied_at=d_recent,
    )
    leading_space_app = await _create_application(
        client,
        auth_headers,
        company="Placeholder Co",
        role="Tab\tRole",
        note="placeholder",
        applied_at=d_old,
    )
    # Bypass Pydantic whitespace stripping to verify lstrip() and control-prefix neutralization
    db_row = (
        await db_session.execute(
            select(Application).where(Application.id == uuid.UUID(str(leading_space_app["id"])))
        )
    ).scalar_one()
    db_row.company = "  =1+1"
    db_row.role = "\t=CMD()"
    db_row.note = "\r=SUM(1,2)"
    await db_session.commit()

    interview_app = await _create_application(
        client,
        auth_headers,
        company="Normal Interview Co",
        role="Backend Engineer",
        applied_at=d_recent,
    )
    assert (
        await client.patch(
            f"/applications/{interview_app['id']}/status",
            json={"status": "interview"},
            headers=auth_headers,
        )
    ).status_code == 200

    # User B application must not leak into User A CSV export
    await _create_application(client, other_auth_headers, company="Other Secret Co")

    export_resp = await client.get("/applications/export", headers=auth_headers)
    assert export_resp.status_code == 200
    assert export_resp.headers["content-type"].startswith("text/csv")
    assert "charset=utf-8" in export_resp.headers["content-type"].lower()
    assert (
        export_resp.headers["content-disposition"]
        == 'attachment; filename="hiretrack-applications.csv"'
    )

    reader = csv.DictReader(io.StringIO(export_resp.text))
    assert reader.fieldnames == [
        "id",
        "company",
        "role",
        "status",
        "applied_at",
        "salary_range",
        "url",
        "note",
        "created_at",
        "updated_at",
    ]
    rows = list(reader)
    assert len(rows) == 3
    by_id = {row["id"]: row for row in rows}
    assert all(row["company"] != "Other Secret Co" for row in rows)

    f_row = by_id[str(formula_app["id"])]
    assert f_row["company"] == "'=CMD('calc')"
    assert f_row["role"] == "'+1+2"
    assert f_row["salary_range"] == "'-100"
    assert f_row["note"] == "'@SUM(A1:A2)"

    s_row = by_id[str(leading_space_app["id"])]
    assert s_row["company"] == "'  =1+1"
    assert s_row["role"] == "'\t=CMD()"
    assert s_row["note"] == "'\r=SUM(1,2)"

    # Filter: status
    by_status = await client.get("/applications/export?status=interview", headers=auth_headers)
    assert by_status.status_code == 200
    status_rows = list(csv.DictReader(io.StringIO(by_status.text)))
    assert [r["company"] for r in status_rows] == ["Normal Interview Co"]

    # Filter: company
    by_company = await client.get(
        "/applications/export", params={"company": "interview"}, headers=auth_headers
    )
    assert by_company.status_code == 200
    company_rows = list(csv.DictReader(io.StringIO(by_company.text)))
    assert [r["company"] for r in company_rows] == ["Normal Interview Co"]

    # Filter: date_from / date_to
    by_dates = await client.get(
        "/applications/export",
        params={"date_from": d_old, "date_to": d_old},
        headers=auth_headers,
    )
    assert by_dates.status_code == 200
    date_rows = list(csv.DictReader(io.StringIO(by_dates.text)))
    assert [r["id"] for r in date_rows] == [str(leading_space_app["id"])]

    # Invalid date range -> 422
    bad_dates = await client.get(
        "/applications/export",
        params={"date_from": d_recent, "date_to": d_old},
        headers=auth_headers,
    )
    assert bad_dates.status_code == 422
