"""users 資料表與 UserRepository 的測試（auth 用的帳號存取）。"""

import pytest

from app.user_repository import UsernameTaken


@pytest.fixture
def user_repo(client):
    return client.app.state.user_repo


def test_create_and_find_user(user_repo):
    user = user_repo.create_user("alice", "hashed-value")
    assert isinstance(user.id, int)
    assert user.created_at.utcoffset().total_seconds() == 0

    assert user_repo.get_user(user.id).username == "alice"
    assert user_repo.get_user_by_username("alice").password_hash == "hashed-value"
    assert user_repo.get_user_by_username("nobody") is None
    assert user_repo.get_user(9999) is None


def test_username_must_be_unique(user_repo):
    user_repo.create_user("alice", "h1")
    with pytest.raises(UsernameTaken):
        user_repo.create_user("alice", "h2")
    assert user_repo.create_user("bob", "h3").username == "bob"  # 失敗後還能正常寫入


def test_users_and_members_are_separate(client, user_repo):
    """建群組成員不會變成帳號，反之亦然；members 沒有密碼欄位。"""
    client.post("/groups", json={"name": "墾丁", "members": ["alice", "bob"]})
    assert user_repo.get_user_by_username("alice") is None
    user_repo.create_user("carol", "h")
    from app.models import MemberRow

    assert "password_hash" not in MemberRow.__table__.c
