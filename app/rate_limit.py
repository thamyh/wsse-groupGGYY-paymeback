"""登入失敗次數限制：擋住對同一個帳號大量猜密碼。

規則（次數與時間可由環境變數調整，見 app/config.py）：
- 同一個帳號在 LOGIN_LOCKOUT_SECONDS 內登入失敗 LOGIN_MAX_ATTEMPTS 次 → 鎖住 LOGIN_LOCKOUT_SECONDS
- 鎖住期間就算密碼正確也拒絕（回 429），而且不跑 bcrypt
- 登入成功就清除該帳號的失敗紀錄
- 不存在的帳號也一樣計算，否則「會被鎖」就等於「帳號存在」，又變成探測帳號的管道

限制：紀錄存在單一伺服器的記憶體裡，重啟就清空，多台伺服器之間也不共用。
本專案在 Render 上只跑一台，足以擋下單純的暴力猜測；要跨機器時應改存資料庫或 Redis。
"""

import math
import threading
import time
from collections import deque
from typing import Callable, Deque, Dict, Optional

# 追蹤的帳號數超過這個量時，順手清掉過期紀錄，避免有人用大量亂打的帳號名稱塞爆記憶體
_PRUNE_THRESHOLD = 10_000


class LoginRateLimiter:
    def __init__(
        self,
        max_attempts: int,
        lockout_seconds: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_attempts = max_attempts
        self.lockout_seconds = lockout_seconds
        self.clock = clock  # 測試時換成假時鐘
        self._failures: Dict[str, Deque[float]] = {}
        self._locked_until: Dict[str, float] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _key(username: str) -> str:
        return username.strip().lower()

    def retry_after(self, username: str) -> Optional[int]:
        """帳號被鎖住時回傳還要等幾秒；沒被鎖回傳 None。"""
        key = self._key(username)
        with self._lock:
            until = self._locked_until.get(key)
            if until is None:
                return None
            remaining = until - self.clock()
            if remaining <= 0:
                del self._locked_until[key]
                self._failures.pop(key, None)
                return None
            return max(1, math.ceil(remaining))

    def record_failure(self, username: str) -> bool:
        """記一次失敗；這次失敗讓帳號被鎖住時回傳 True。"""
        key = self._key(username)
        now = self.clock()
        with self._lock:
            attempts = self._failures.setdefault(key, deque())
            attempts.append(now)
            while attempts and now - attempts[0] > self.lockout_seconds:
                attempts.popleft()  # 太久以前的失敗不算
            locked = len(attempts) >= self.max_attempts
            if locked:
                self._locked_until[key] = now + self.lockout_seconds
                attempts.clear()
            if len(self._failures) > _PRUNE_THRESHOLD:
                self._prune(now)
            return locked

    def record_success(self, username: str) -> None:
        key = self._key(username)
        with self._lock:
            self._failures.pop(key, None)
            self._locked_until.pop(key, None)

    def _prune(self, now: float) -> None:
        for key in [k for k, q in self._failures.items() if not q or now - q[-1] > self.lockout_seconds]:
            del self._failures[key]
        for key in [k for k, until in self._locked_until.items() if until <= now]:
            del self._locked_until[key]
