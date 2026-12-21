# 自動化測試 Automated Testing

## 一句話

**111 個自動化測試、程式碼覆蓋率 92%**；每次 push 與 PR 由 GitHub Actions 自動執行，
每個測試各自使用一個暫存 SQLite 資料庫，互不污染、結果可重現。

```powershell
pytest                                     # 全部測試
pytest --cov=app --cov-report=term-missing # 附覆蓋率與未覆蓋的行號
```

## 測試分層

| 層 | 檔案 | 數量 | 測什麼 | 依賴 |
|---|---|---:|---|---|
| 演算法單元測試 | `tests/test_settlement.py` | 10 | 最少轉帳演算法本身 | 純函式，不需要 FastAPI 或資料庫 |
| 資料庫層 | `tests/test_database.py` | 19 | 資料表、約束條件、重啟後資料還在、`DATABASE_URL` 切換 | SQLAlchemy + 暫存 SQLite |
| 帳號資料層 | `tests/test_users.py` | 3 | `users` 表的新增、查詢、唯一性 | SQLAlchemy + 暫存 SQLite |
| API 端到端 | `tests/test_api.py` | 23 | Client → API → Service → Repository → DB，墾丁情境與各種錯誤 | 完整 App |
| 安全性與維運 | `tests/test_auth.py` | 37 | 註冊登入、帳號大小寫、401、偽造／過期 token、500 格式、`/health`、日誌與安全事件 | 完整 App |
| 登入次數限制 | `tests/test_rate_limit.py` | 11 | 失敗 5 次鎖住、解鎖、清零、過期、不存在的帳號 | 完整 App＋假時鐘 |
| 設定 | `tests/test_config.py` | 8 | `JWT_SECRET`／`APP_ENV` 規則，含實際啟動 App | 子行程 |
| **合計** | | **111** | | |

數量為 pytest 實際收集的測試數（含 `parametrize` 展開）。

## 測試隔離

`tests/conftest.py` 提供的 fixture，測試函式把參數名稱寫上就能用：

| fixture | 內容 |
|---|---|
| `db_url` | 這個測試專用的暫存 SQLite 檔，測試結束 pytest 自動刪除 |
| `app` | 連到上面那個資料庫的全新 App |
| `anon_client` | 未登入的 client（測 401 用） |
| `client` | 已註冊、已登入、自動帶 `Authorization: Bearer <token>` 的 client |
| `db_session` | 直接操作資料庫的 Session |

因此測試**不會碰到本機的 `paymeback.db`，也不會碰到正式資料庫**；CI 不需要任何密碼或連線字串。

## 三個不只是「比對答案」的測試

一般測試是「輸入 A，應該得到 B」。結算演算法的正確性很難只靠幾組固定答案證明，所以另外用了三種方法：

| 測試 | 方法 | 證明了什麼 |
|---|---|---|
| `test_exact_matches_brute_force_on_small_cases` | **暴力法當標準答案**：小人數時窮舉所有可能，跟精確解比對 | 「最少轉帳」真的是最少，不是剛好過了幾組範例 |
| `test_random_exact_is_never_worse_than_greedy` | **隨機產生淨額、驗證不變量**：精確解 ≤ 貪婪法 ≤ 非零人數 − 1，且轉完每個人都歸零 | 任何輸入都滿足商業規則 BR-06（Property-based testing 的思路） |
| `test_result_is_deterministic` | 同樣輸入跑多次 | 結果穩定，Demo 不會每次答案不同 |

## 商業規則 ↔ 測試對應

| 規則 | 內容 | 驗證的測試 |
|---|---|---|
| BR-01 | 金額為正整數元 | `test_amount_must_be_positive_integer`、`test_database_rejects_non_positive_amount` |
| BR-02 | 付款人與分攤者都必須是群組成員 | `test_payer_must_be_member`、`test_database_rejects_payer_from_another_group` |
| BR-03 | 自訂金額加總等於支出金額 | `test_custom_split`、`test_custom_split_sum_must_match` |
| BR-04 | 平分尾差依加入順序每人多 1 元 | `test_equal_split_remainder_follows_join_order` |
| BR-05 | 淨額總和恆為 0 | `test_kenting_full_flow`、`test_sum_not_zero_is_rejected` |
| BR-06 | 只由負轉正、筆數 ≤ 非零人數 − 1 | `test_random_exact_is_never_worse_than_greedy`、`test_exact_matches_brute_force_on_small_cases` |
| BR-07 | 有紀錄的成員不可移除 | `test_member_with_records_cannot_be_removed`、`test_member_with_records_cannot_be_deleted_at_db_level` |
| BR-08 | 每群組 2～30 人 | `test_group_is_limited_to_30_members`、`test_need_at_least_two_members_to_add_expense` |
| BR-09 | 密碼只存雜湊、帳號不重複 | `test_password_is_hashed_not_stored_in_plaintext`、`test_duplicate_username_is_rejected`、`test_username_must_be_unique` |
| BR-10 | 業務端點需要有效 token | `test_protected_endpoint_without_token_returns_401`（9 個端點）等 |
| BR-11 | 登入失敗 5 次鎖 5 分鐘 | `test_locked_after_max_failures_even_with_correct_password`、`test_unlocks_after_lockout_period`、`test_unknown_username_is_locked_too` |

BR-01、02、07 **同時在 Service 層與資料庫層各測一次**：即使 Service 的檢查被繞過，資料庫約束也會擋下來。

## 錯誤路徑

不只測成功的情況。每一種錯誤狀態碼都有對應測試，且都檢查回應符合統一格式
`{"error": {"code": ..., "message": ...}}`：

| 狀態碼 | 測到的錯誤碼 |
|---|---|
| 401 | `UNAUTHORIZED`、`INVALID_TOKEN`、`TOKEN_EXPIRED`、`INVALID_CREDENTIALS` |
| 404 | `GROUP_NOT_FOUND` 等 |
| 409 | `DUPLICATE_MEMBER_NAME`、`MEMBER_HAS_RECORDS`、`USERNAME_TAKEN` 等 |
| 422 | `VALIDATION_ERROR`、`SHARES_SUM_MISMATCH`、`DUPLICATE_PARTICIPANT` 等 |
| 429 | `TOO_MANY_LOGIN_ATTEMPTS`（並檢查 `Retry-After`） |
| 500 | `INTERNAL_ERROR`（並檢查有請求編號、沒有洩漏內部錯誤訊息） |
| 503 | `/health` 在資料庫連不上時 |

## 覆蓋率

| 範圍 | 覆蓋率 |
|---|---:|
| 全部 `app/` | 92% |
| 扣除 `app/dbtool.py`（Demo 用的命令列小工具，不屬於 API） | 97% |

主要模組：`settlement.py` 98%、`repository.py` 99%、`auth.py` 97%、`services.py` 96%、
`user_repository.py`／`models.py`／`config.py` 100%。

## 與 CI 的關係

`.github/workflows/ci.yml` 在每次 push 與 PR 時執行：

1. `test` job：安裝 `requirements.txt`，執行 `pytest`
2. `docker` job（`test` 通過才跑）：`docker build` → 啟動容器 → 重試打 `/health` 直到 200

CI 刻意**不連正式資料庫、不放任何密碼**：`DATABASE_URL` 沒設時自動用 SQLite，
`JWT_SECRET` 沒設時用開發預設值（只有 `APP_ENV=production` 才會強制要求）。
所以紅叉只代表程式本身有問題，不會因為外部服務狀態而失敗。
