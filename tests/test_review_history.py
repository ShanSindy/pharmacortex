"""Review history in the recommendation list."""


def test_reviewed_at_comes_from_the_audit_row_and_pending_items_have_none(client, tokens):
    assert client.post("/recommendations/generate", headers=tokens["ana"]).status_code == 200
    pending = client.get("/recommendations?status=pending", headers=tokens["vera"]).json()["items"]
    target = next(i for i in pending if i["created_at"])
    assert target["reviewed_at"] is None
    assert client.post(f"/recommendations/{target['id']}/review", headers=tokens["ana"], json={"decision": "accepted", "note": "checked quantities"}).status_code == 200
    got = next(i for i in client.get("/recommendations?status=accepted", headers=tokens["vera"]).json()["items"] if i["id"] == target["id"])
    assert got["reviewed_at"] and got["reviewed_at"] >= got["created_at"] and got["reviewed_by"] == "ana"
    assert all(i["reviewed_at"] is None for i in client.get("/recommendations?status=pending", headers=tokens["vera"]).json()["items"])
    assert client.get("/recommendations").status_code == 401


def test_review_times_is_one_query_for_the_page_and_unknown_when_there_is_no_audit_row(client, tokens):
    from sqlalchemy import event, select

    from pharmacortex.api import db, services
    from pharmacortex.api import models as m
    assert client.post("/recommendations/generate", headers=tokens["ana"]).status_code == 200
    with db.session() as s:
        recs = list(s.scalars(select(m.Recommendation).order_by(m.Recommendation.id.desc()).limit(40)))
        assert services.review_times(s, []) == {}
        seen: list[str] = []
        def capture(conn, cursor, statement, *rest):
            seen.append(statement)
        engine = s.get_bind()
        event.listen(engine, "before_cursor_execute", capture)
        try:
            out = services.review_times(s, recs)
        finally:
            event.remove(engine, "before_cursor_execute", capture)
    assert sum("audit_log" in q for q in seen) == 1     # one statement for the whole page, whatever its size
    reviewed_ids = {r.id for r in recs if r.status != "pending"}
    assert set(out) <= reviewed_ids                      # an item without a review audit row has no time (unknown), never a guess


def test_a_forbidden_or_failed_review_attempt_does_not_create_a_review_time(client, tokens):
    assert client.post("/recommendations/generate", headers=tokens["ana"]).status_code == 200
    target = client.get("/recommendations?status=pending", headers=tokens["vera"]).json()["items"][0]
    assert client.post(f"/recommendations/{target['id']}/review", headers=tokens["vera"], json={"decision": "accepted", "note": "x"}).status_code == 403
    got = next(i for i in client.get("/recommendations", headers=tokens["vera"]).json()["items"] if i["id"] == target["id"])
    assert got["status"] == "pending" and got["reviewed_at"] is None
