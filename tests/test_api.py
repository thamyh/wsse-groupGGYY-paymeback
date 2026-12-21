"""API 端到端測試：用墾丁情境跑完整流程，並檢查商業規則與錯誤格式。

所有測試都透過 conftest.py 的 `client` fixture，請求會自動帶 Authorization token。
"""

import pytest

MEMBERS = ["小明", "小華", "小美", "阿傑", "阿哲", "小芳"]  # 對應 m1 ~ m6
ALL = ["m1", "m2", "m3", "m4", "m5", "m6"]


# client fixture 在 tests/conftest.py：每個測試都用自己的暫存資料庫，且已登入帶 token


@pytest.fixture
def group_id(client):
    response = client.post("/groups", json={"name": "墾丁出遊", "members": MEMBERS})
    assert response.status_code == 201
    return response.json()["id"]


def add_expense(client, gid, payer, amount, participants=ALL, description="支出"):
    return client.post(
        f"/groups/{gid}/expenses",
        json={"description": description, "payerId": payer, "amount": amount, "participantIds": participants},
    )


def add_kenting_expenses(client, gid):
    for payer, amount, participants, desc in [
        ("m4", 7200, ALL, "民宿住宿"),
        ("m3", 4200, ALL, "海鮮晚餐"),
        ("m6", 1800, ALL, "租機車"),
        ("m5", 480, ALL, "早餐"),
        ("m1", 480, ["m1", "m2", "m4", "m6"], "超商零食"),
    ]:
        assert add_expense(client, gid, payer, amount, participants, desc).status_code == 201


def nets(client, gid):
    body = client.get(f"/groups/{gid}/balances").json()
    return {row["name"]: row["net"] for row in body["balances"]}


# ---------- 完整情境 ----------


def test_kenting_full_flow(client, group_id):
    add_kenting_expenses(client, group_id)

    assert nets(client, group_id) == {
        "小明": -1920, "小華": -2400, "小美": 1920, "阿傑": 4800, "阿哲": -1800, "小芳": -600,
    }

    settlement = client.get(f"/groups/{group_id}/settlement").json()
    assert settlement["algorithm"] == "exact"
    assert settlement["transferCount"] == 4

    # 照著建議還款
    for t in settlement["transfers"]:
        response = client.post(
            f"/groups/{group_id}/payments",
            json={"fromMemberId": t["from"], "toMemberId": t["to"], "amount": t["amount"]},
        )
        assert response.status_code == 201

    assert all(net == 0 for net in nets(client, group_id).values())
    assert client.get(f"/groups/{group_id}/settlement").json()["transferCount"] == 0
    assert len(client.get(f"/groups/{group_id}/payments").json()) == 4


# ---------- 群組與成員 ----------


def test_group_id_is_uuid_and_members_in_join_order(client, group_id):
    body = client.get(f"/groups/{group_id}").json()
    assert len(group_id) == 36
    assert [m["id"] for m in body["members"]] == ALL
    assert body["currency"] == "TWD"


def test_unknown_group_returns_404_with_error_format(client):
    response = client.get("/groups/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "GROUP_NOT_FOUND"


def test_duplicate_member_name_is_rejected(client, group_id):
    response = client.post(f"/groups/{group_id}/members", json={"name": "小明"})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DUPLICATE_MEMBER_NAME"


def test_duplicate_names_when_creating_group_store_nothing(client):
    response = client.post("/groups", json={"name": "重複", "members": ["小明", "小明"]})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DUPLICATE_MEMBER_NAME"


def test_group_is_limited_to_30_members(client):
    gid = client.post("/groups", json={"name": "大社團", "members": [f"人{i}" for i in range(30)]}).json()["id"]
    response = client.post(f"/groups/{gid}/members", json={"name": "第31人"})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "GROUP_FULL"


def test_member_with_records_cannot_be_removed(client, group_id):
    add_expense(client, group_id, "m1", 600)
    response = client.delete(f"/groups/{group_id}/members/m1")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "MEMBER_HAS_RECORDS"


def test_member_without_records_can_be_removed(client, group_id):
    add_expense(client, group_id, "m1", 500, ["m1", "m2"])
    assert client.delete(f"/groups/{group_id}/members/m6").status_code == 204
    assert client.delete(f"/groups/{group_id}/members/m6").status_code == 404
    # 刪掉的 ID 不會被重複使用
    assert client.post(f"/groups/{group_id}/members", json={"name": "新朋友"}).json()["id"] == "m7"


# ---------- 支出與商業規則 ----------


def test_equal_split_remainder_follows_join_order(client, group_id):
    # BR-04：100 元 3 人 → 34、33、33（就算傳入順序打亂，也依加入順序分配尾差）
    body = add_expense(client, group_id, "m1", 100, ["m3", "m1", "m2"]).json()
    assert body["shares"] == [
        {"memberId": "m1", "amount": 34},
        {"memberId": "m2", "amount": 33},
        {"memberId": "m3", "amount": 33},
    ]


def test_custom_split(client, group_id):
    response = client.post(
        f"/groups/{group_id}/expenses",
        json={
            "description": "KTV",
            "payerId": "m2",
            "amount": 1000,
            "splitType": "custom",
            "shares": [{"memberId": "m1", "amount": 600}, {"memberId": "m2", "amount": 400}],
        },
    )
    assert response.status_code == 201
    assert nets(client, group_id)["小明"] == -600


def test_custom_split_sum_must_match(client, group_id):
    response = client.post(
        f"/groups/{group_id}/expenses",
        json={
            "description": "KTV",
            "payerId": "m2",
            "amount": 1000,
            "splitType": "custom",
            "shares": [{"memberId": "m1", "amount": 600}, {"memberId": "m2", "amount": 300}],
        },
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "SHARES_SUM_MISMATCH"


def test_payer_must_be_member(client, group_id):
    response = add_expense(client, group_id, "m99", 100)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "MEMBER_NOT_IN_GROUP"


def test_duplicate_participant_is_rejected(client, group_id):
    response = add_expense(client, group_id, "m1", 100, ["m1", "m1"])
    assert response.json()["error"]["code"] == "DUPLICATE_PARTICIPANT"


@pytest.mark.parametrize("amount", [0, -100, 100.5, "100"])
def test_amount_must_be_positive_integer(client, group_id, amount):
    response = add_expense(client, group_id, "m1", amount)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_equal_split_requires_participants(client, group_id):
    response = client.post(
        f"/groups/{group_id}/expenses", json={"description": "x", "payerId": "m1", "amount": 100}
    )
    assert response.status_code == 422


def test_need_at_least_two_members_to_add_expense(client):
    gid = client.post("/groups", json={"name": "一個人", "members": ["小明"]}).json()["id"]
    response = add_expense(client, gid, "m1", 100, ["m1"])
    assert response.json()["error"]["code"] == "NOT_ENOUGH_MEMBERS"


def test_update_and_delete_expense(client, group_id):
    expense_id = add_expense(client, group_id, "m1", 600).json()["id"]
    updated = client.put(
        f"/groups/{group_id}/expenses/{expense_id}",
        json={"description": "改金額", "payerId": "m2", "amount": 1200, "participantIds": ALL},
    )
    assert updated.status_code == 200
    assert nets(client, group_id)["小華"] == 1000

    assert client.delete(f"/groups/{group_id}/expenses/{expense_id}").status_code == 204
    assert client.get(f"/groups/{group_id}/expenses/{expense_id}").status_code == 404
    assert all(net == 0 for net in nets(client, group_id).values())


# ---------- 還款 ----------


def test_cannot_pay_yourself(client, group_id):
    response = client.post(
        f"/groups/{group_id}/payments", json={"fromMemberId": "m1", "toMemberId": "m1", "amount": 100}
    )
    assert response.json()["error"]["code"] == "SAME_MEMBER"


# ---------- 不存資料的結算計算 ----------


def test_calculate_without_group(client):
    response = client.post(
        "/settlements/calculate",
        json={"balances": {"小明": -1920, "小華": -2400, "小美": 1920, "阿傑": 4800, "阿哲": -1800, "小芳": -600}},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["transferCount"] == 4
    assert "groupId" not in body
    assert {"from": "小明", "to": "小美", "amount": 1920} in body["transfers"]


def test_calculate_rejects_non_zero_sum(client):
    response = client.post("/settlements/calculate", json={"balances": {"a": -100, "b": 50}})
    assert response.status_code == 422
