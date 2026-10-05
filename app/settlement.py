"""最少轉帳結算演算法（Minimum Transfers Settlement）。

這個模組是純演算法，不依賴 FastAPI，可以單獨測試。

輸入：每個人的淨額（Net Balance）
    正數 = 該收錢（多付了），負數 = 該付錢（少付了），全體總和必須為 0。
輸出：轉帳清單，每筆都是「淨額為負者 → 淨額為正者」（BR-06）。

核心觀念：
    把所有人分成「淨額加總剛好為 0」的小組，一個 k 人小組最多 k - 1 筆就能結清。
    所以：最少轉帳數 = 非零人數 - 最多能分成幾組。
    「最多能分成幾組」是 NP-hard 問題，因此採混合策略：
      - 非零人數 <= EXACT_LIMIT：位元 DP 求精確解，時間 O(2^n * n)
      - 非零人數 >  EXACT_LIMIT：貪婪法，保證不超過「非零人數 - 1」筆
"""

from dataclasses import dataclass
from typing import Dict, List, Sequence, Tuple

# 精確解的人數上限：原型實測 15 人約 30 ms，每多 1 人時間約變 2～3 倍
EXACT_LIMIT = 15

ALGORITHM_EXACT = "exact"
ALGORITHM_GREEDY = "greedy"


@dataclass(frozen=True)
class Transfer:
    """一筆轉帳：debtor 付 amount 元給 creditor。"""

    debtor: str
    creditor: str
    amount: int


@dataclass(frozen=True)
class SettlementResult:
    algorithm: str
    transfers: List[Transfer]


def settle(balances: Dict[str, int], exact_limit: int = EXACT_LIMIT) -> SettlementResult:
    """依淨額產生結算建議（混合策略）。

    balances 的順序會影響「同樣最少筆數時」選哪一種轉法，但結果一定是確定的（相同輸入 → 相同輸出）。
    """
    for key, value in balances.items():
        if not isinstance(value, int) or isinstance(value, bool):
            raise TypeError(f"{key} 的淨額必須是整數")
    total = sum(balances.values())
    if total != 0:
        raise ValueError(f"淨額總和必須為 0，目前為 {total}")

    items = [(key, value) for key, value in balances.items() if value != 0]
    if len(items) <= exact_limit:
        return SettlementResult(ALGORITHM_EXACT, exact_settle(items))
    return SettlementResult(ALGORITHM_GREEDY, greedy_settle(items))


def greedy_settle(items: Sequence[Tuple[str, int]]) -> List[Transfer]:
    """貪婪法：每次由「欠最多的人」付給「該收最多的人」。

    每一步至少讓一個人歸零、最後一步讓兩個人同時歸零，所以最多「非零人數 - 1」筆，
    但不保證最少。金額相同時，取輸入順序較前面的人，讓結果固定。
    """
    credits = [[key, value] for key, value in items if value > 0]
    debts = [[key, -value] for key, value in items if value < 0]
    transfers: List[Transfer] = []
    while credits and debts:
        ci = max(range(len(credits)), key=lambda i: credits[i][1])
        di = max(range(len(debts)), key=lambda i: debts[i][1])
        amount = min(credits[ci][1], debts[di][1])
        transfers.append(Transfer(debtor=debts[di][0], creditor=credits[ci][0], amount=amount))
        credits[ci][1] -= amount
        debts[di][1] -= amount
        if credits[ci][1] == 0:
            credits.pop(ci)
        if debts[di][1] == 0:
            debts.pop(di)
    return transfers


def exact_settle(items: Sequence[Tuple[str, int]]) -> List[Transfer]:
    """位元 DP：找出最多能分成幾個「總和為 0」的小組，再在每組內用貪婪法配對。

    dp[mask] = 子集合 mask 最多能切成幾個總和為 0 的小組。
    轉移：從 mask 拿掉任一個人 i，dp[mask] = max(dp[mask - i]) + (mask 總和為 0 ? 1 : 0)
    """
    names = [key for key, _ in items]
    values = [value for _, value in items]
    n = len(values)
    if n == 0:
        return []

    size = 1 << n
    full = size - 1

    # subset_sum[mask]：mask 內所有人的淨額總和
    subset_sum = [0] * size
    for mask in range(1, size):
        lowest = mask & -mask
        subset_sum[mask] = subset_sum[mask ^ lowest] + values[lowest.bit_length() - 1]

    dp = [0] * size
    for mask in range(1, size):
        best = 0
        rest = mask
        while rest:
            lowest = rest & -rest
            rest ^= lowest
            if dp[mask ^ lowest] > best:
                best = dp[mask ^ lowest]
        dp[mask] = best + (1 if subset_sum[mask] == 0 else 0)

    # 回推：沿著 DP 的最佳路徑一次拿掉一個人，得到一個排列
    order: List[int] = []
    mask = full
    while mask:
        bonus = 1 if subset_sum[mask] == 0 else 0
        rest = mask
        while rest:
            lowest = rest & -rest
            rest ^= lowest
            if dp[mask ^ lowest] + bonus == dp[mask]:
                order.append(lowest.bit_length() - 1)
                mask ^= lowest
                break
    order.reverse()

    # 排列的前綴總和每次回到 0，就切出一個小組
    groups: List[List[int]] = []
    current: List[int] = []
    running = 0
    for index in order:
        current.append(index)
        running += values[index]
        if running == 0:
            groups.append(current)
            current = []

    transfers: List[Transfer] = []
    for group in groups:
        # 組內維持原本的輸入順序，讓結果比較直覺
        group_items = [(names[i], values[i]) for i in sorted(group)]
        transfers.extend(greedy_settle(group_items))
    return transfers


def min_transfer_count(balances: Dict[str, int]) -> int:
    """回傳理論最少轉帳數（只適合人數不多時使用，主要給測試用）。"""
    items = [(k, v) for k, v in balances.items() if v != 0]
    return len(exact_settle(items))
