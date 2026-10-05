"""結算演算法的單元測試與隨機測試。"""

import random

import pytest

from app.settlement import (
    ALGORITHM_EXACT,
    ALGORITHM_GREEDY,
    exact_settle,
    greedy_settle,
    settle,
)

# 墾丁情境：6 人、5 筆支出算出來的淨額
KENTING = {"小明": -1920, "小華": -2400, "小美": 1920, "阿傑": 4800, "阿哲": -1800, "小芳": -600}


def apply(balances, transfers):
    """照著轉帳清單轉完之後，每個人剩下的淨額。"""
    remaining = dict(balances)
    for t in transfers:
        remaining[t.debtor] += t.amount
        remaining[t.creditor] -= t.amount
    return remaining


def assert_valid(balances, transfers):
    for t in transfers:
        assert t.amount > 0
        assert t.debtor != t.creditor
        assert balances[t.debtor] < 0, "BR-06：只能由淨額為負者付錢"
        assert balances[t.creditor] > 0, "BR-06：只能付給淨額為正者"
    assert all(v == 0 for v in apply(balances, transfers).values()), "轉完之後所有人都要歸零"


def random_balances(rng, n, scale=50):
    values = [rng.randint(-scale, scale) * 10 for _ in range(n - 1)]
    values.append(-sum(values))
    return {f"p{i}": v for i, v in enumerate(values)}


def test_kenting_exact_needs_4_transfers():
    result = settle(KENTING)
    assert result.algorithm == ALGORITHM_EXACT
    assert len(result.transfers) == 4
    assert_valid(KENTING, result.transfers)
    pairs = {(t.debtor, t.creditor, t.amount) for t in result.transfers}
    assert ("小明", "小美", 1920) in pairs  # 剛好抵銷的兩個人直接結清


def test_kenting_greedy_needs_5_transfers():
    transfers = greedy_settle(list(KENTING.items()))
    assert len(transfers) == 5
    assert_valid(KENTING, transfers)


def test_all_zero_or_empty_needs_no_transfer():
    assert settle({}).transfers == []
    assert settle({"a": 0, "b": 0}).transfers == []


def test_two_people():
    result = settle({"a": -500, "b": 500})
    assert [(t.debtor, t.creditor, t.amount) for t in result.transfers] == [("a", "b", 500)]


def test_sum_not_zero_is_rejected():
    with pytest.raises(ValueError):
        settle({"a": -100, "b": 50})


def test_non_integer_is_rejected():
    with pytest.raises(TypeError):
        settle({"a": -0.5, "b": 0.5})


def test_switches_to_greedy_above_limit():
    rng = random.Random(1)
    balances = random_balances(rng, 20)
    result = settle(balances)
    assert result.algorithm == ALGORITHM_GREEDY
    assert_valid(balances, result.transfers)
    nonzero = sum(1 for v in balances.values() if v)
    assert len(result.transfers) <= nonzero - 1


def test_result_is_deterministic():
    assert settle(KENTING) == settle(dict(KENTING))


def test_random_exact_is_never_worse_than_greedy():
    """隨機測試：精確解 <= 貪婪法 <= 非零人數 - 1，且轉完都歸零。"""
    rng = random.Random(2026)
    for _ in range(500):
        balances = random_balances(rng, rng.randint(2, 9), scale=20)
        items = list(balances.items())
        exact = exact_settle(items)
        greedy = greedy_settle(items)
        assert_valid(balances, exact)
        assert_valid(balances, greedy)
        nonzero = sum(1 for v in balances.values() if v)
        assert len(exact) <= len(greedy) <= max(nonzero - 1, 0)


def test_exact_matches_brute_force_on_small_cases():
    """小人數時用暴力法驗證精確解真的是最少。"""
    from itertools import combinations

    def brute_force_groups(values):
        # 最多能切成幾個總和為 0 的非空子集合
        n = len(values)
        best = {0: 0}

        def solve(mask):
            if mask in best:
                return best[mask]
            members = [i for i in range(n) if mask >> i & 1]
            first = members[0]
            others = members[1:]
            result = 0
            for r in range(len(others) + 1):
                for combo in combinations(others, r):
                    sub = (1 << first) | sum(1 << i for i in combo)
                    if sum(values[i] for i in members if sub >> i & 1) == 0:
                        result = max(result, 1 + solve(mask & ~sub))
            best[mask] = result
            return result

        return solve((1 << n) - 1)

    rng = random.Random(7)
    for _ in range(200):
        balances = random_balances(rng, rng.randint(2, 7), scale=6)
        values = [v for v in balances.values() if v != 0]
        expected = len(values) - brute_force_groups(values) if values else 0
        assert len(exact_settle(list(balances.items()))) == expected
