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
