# 你錢給我（PayMeBack）

多人分帳與最少轉帳結算 Web Service

| 項目 | 內容 |
|---|---|
| Project Title | 你錢給我（PayMeBack） |
| Group Number | GGYY |
| Members | 李集雋、陳宗佑、譚彥行、龔泓儒、謝長陵、邱旭廷 |
| 技術 | Python + FastAPI + SQLAlchemy（本機 SQLite、正式環境 PostgreSQL） |

## Problem Statement

多人共同消費時，錢由不同人輪流先付；事後要算清「誰該給誰多少」既麻煩又容易出錯，而且轉帳次數很多。
以範例情境（6 人出遊、5 筆支出）來說，每筆各自還錢要轉 23 次，用本服務的結算建議只要 4 次。

## Target Users

- **代墊者／記帳者（Organizer）**：常先刷卡、負責整理帳目的人，需要快速記帳並自動算出誰欠多少。
- **一般參與者（Participant）**：只想知道自己要付多少、付給誰，轉帳越少越好。
- **串接開發者（API Consumer）**：想在自己的網頁、App 或 Bot 加入分帳功能，需要清楚的 API 文件。

## MVP Scope

- 群組與成員：建立、查詢、移除
- 支出：新增、查詢、修改、刪除（平分＋自訂金額）
- 每人淨額計算
- 最少轉帳結算建議（精確解＋貪婪法自動切換）
- 還款紀錄
- 資料存進資料庫（SQLite／PostgreSQL），重開伺服器資料還在
- 帳號註冊／登入（JWT），業務 API 需登入才能使用
- Request 日誌與含資料庫狀態的 `/health`
- OpenAPI 文件（Swagger UI）＋自動化測試

不包含：真實金流、多幣別、前端 App（詳見 [docs/proposal.md](docs/proposal.md)）。

> W05 提案時將「使用者登入」列為不包含範圍，後續依課程進度（W09 API Security）提前實作，現已納入 MVP。

---

## 快速開始

需要 Python 3.10 以上。以下是 Windows（PowerShell）指令：

```powershell
cd wsse-groupGGYY-paymeback
py -m venv .venv
.venv\Scripts\Activate.ps1      # macOS / Linux：source .venv/bin/activate
pip install -r requirements.txt

uvicorn app.main:app --reload    # 啟動伺服器
```

打開瀏覽器到 <http://127.0.0.1:8000/docs>，就能在 Swagger UI 直接測試每個 API。

資料預設存在專案資料夾的 `paymeback.db`（SQLite），重開伺服器資料還在。
要接 PostgreSQL 就設環境變數 `DATABASE_URL`，詳見 [docs/database.md](docs/database.md)：

```powershell
$env:DATABASE_URL = "postgresql://帳號:密碼@ep-xxx.neon.tech/neondb?sslmode=require"
```

想直接看資料庫裡存了什麼：`python -m app.dbtool`

執行測試：

```powershell
pytest
```

附覆蓋率：

```powershell
pytest --cov=app --cov-report=term-missing
```

> 如果 PowerShell 不允許執行 `Activate.ps1`，先執行 `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`。

## 環境變數

本機開發與 CI 不設也能跑（使用開發用預設金鑰並在日誌提出警告）。**正式環境請設 `APP_ENV=production` 與 `JWT_SECRET`**，只設前者沒設後者時服務會直接報錯、不啟動。

| 變數 | 預設 | 說明 |
|---|---|---|
| `APP_ENV` | `development` | 設為 `production` 時強制要求 `JWT_SECRET` |
| `JWT_SECRET` | 開發用預設金鑰 | JWT 簽章金鑰，正式環境必設，否則 token 可被偽造 |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | Access Token 有效分鐘數 |
| `LOGIN_MAX_ATTEMPTS` | `5` | 同一帳號在鎖定時間內允許登入失敗的次數 |
| `LOGIN_LOCKOUT_SECONDS` | `300` | 計算失敗次數的時間範圍，也是鎖住的秒數 |
| `LOG_LEVEL` | `INFO` | 日誌等級 |

## 用 Swagger UI 跑一次墾丁情境

**先登入**（除了 `/auth/*` 與 `/health`，其餘端點都需要 token）：

1. `POST /auth/register`，送 `{"username": "ggyy_demo", "password": "Passw0rd!123"}`
2. `POST /auth/login`，用同一組帳密，複製回傳的 `accessToken`
3. 點 Swagger UI 右上角 **Authorize**，貼上 token 後按 Authorize

接著開始分帳：

1. `POST /groups`，複製回傳的 `id`（之後的 `group_id`）

   ```json
   {"name": "墾丁出遊", "members": ["小明", "小華", "小美", "阿傑", "阿哲", "小芳"]}
   ```

   成員會依加入順序拿到 `m1` ~ `m6`。

2. `POST /groups/{group_id}/expenses`，依序新增 5 筆支出：

   ```json
   {"description": "民宿住宿", "payerId": "m4", "amount": 7200, "participantIds": ["m1","m2","m3","m4","m5","m6"]}
   {"description": "海鮮晚餐", "payerId": "m3", "amount": 4200, "participantIds": ["m1","m2","m3","m4","m5","m6"]}
   {"description": "租機車",   "payerId": "m6", "amount": 1800, "participantIds": ["m1","m2","m3","m4","m5","m6"]}
   {"description": "早餐",     "payerId": "m5", "amount": 480,  "participantIds": ["m1","m2","m3","m4","m5","m6"]}
   {"description": "超商零食", "payerId": "m1", "amount": 480,  "participantIds": ["m1","m2","m4","m6"]}
   ```

3. `GET /groups/{group_id}/balances` → 小明 −1920、小華 −2400、小美 +1920、阿傑 +4800、阿哲 −1800、小芳 −600
4. `GET /groups/{group_id}/settlement` → 4 筆轉帳

   ```json
   {
     "algorithm": "exact",
     "transferCount": 4,
     "transfers": [
       {"from": "m2", "to": "m4", "amount": 2400, "fromName": "小華", "toName": "阿傑"},
       {"from": "m5", "to": "m4", "amount": 1800, "fromName": "阿哲", "toName": "阿傑"},
       {"from": "m6", "to": "m4", "amount": 600,  "fromName": "小芳", "toName": "阿傑"},
       {"from": "m1", "to": "m3", "amount": 1920, "fromName": "小明", "toName": "小美"}
     ]
   }
   ```

5. `POST /groups/{group_id}/payments` 記錄這 4 筆還款，例如 `{"fromMemberId": "m2", "toMemberId": "m4", "amount": 2400}`
6. 再 `GET /balances`，所有人的 `net` 都是 0 ✔

## API 一覽

除 `/auth/register`、`/auth/login`、`/health` 外，所有端點都需要 `Authorization: Bearer <token>`。

| Method | Endpoint | 功能 | 需求 |
|---|---|---|---|
| POST | `/auth/register` | 註冊帳號 | FR-10 |
| POST | `/auth/login` | 登入取得 Access Token | FR-10 |
| GET | `/auth/me` | 查詢目前登入者 | FR-10 |
| POST | `/groups` | 建立群組（可同時帶成員） | FR-01 |
| GET | `/groups/{group_id}` | 查詢群組與成員 | FR-01 |
| GET / POST | `/groups/{group_id}/members` | 列出／新增成員 | FR-02 |
| DELETE | `/groups/{group_id}/members/{member_id}` | 移除成員 | FR-02、BR-07 |
| GET / POST | `/groups/{group_id}/expenses` | 列出／新增支出 | FR-03、FR-04、FR-08 |
| GET / PUT / DELETE | `/groups/{group_id}/expenses/{expense_id}` | 查詢／修改／刪除支出 | FR-03 |
| GET | `/groups/{group_id}/balances` | 每人淨額 | FR-05 |
| GET | `/groups/{group_id}/settlement` | 最少轉帳結算建議 | FR-06 |
| GET / POST | `/groups/{group_id}/payments` | 列出／記錄還款 | FR-07、FR-08 |
| POST | `/settlements/calculate` | 直接輸入淨額計算結算（不存資料） | FR-09 |
| GET | `/health` | 健康檢查（含資料庫狀態） | — |

自訂金額（custom）的支出這樣送：

```json
{
  "description": "KTV", "payerId": "m2", "amount": 1000, "splitType": "custom",
  "shares": [{"memberId": "m1", "amount": 600}, {"memberId": "m2", "amount": 400}]
}
```

## 錯誤格式

所有錯誤都是同一種格式：

```json
{"error": {"code": "SHARES_SUM_MISMATCH", "message": "分攤金額加總 900 不等於支出金額 1000"}}
```

| HTTP 狀態碼 | 何時發生 | 例子（code） |
|---|---|---|
| 401 | 未登入、token 無效或過期、帳密錯誤 | `UNAUTHORIZED`、`INVALID_TOKEN`、`TOKEN_EXPIRED`、`INVALID_CREDENTIALS` |
| 404 | 找不到群組／成員／支出 | `GROUP_NOT_FOUND`、`MEMBER_NOT_FOUND`、`EXPENSE_NOT_FOUND` |
| 409 | 和現有資料衝突 | `GROUP_FULL`、`DUPLICATE_MEMBER_NAME`、`MEMBER_HAS_RECORDS`、`USERNAME_TAKEN` |
| 422 | 輸入格式錯誤或違反商業規則 | `VALIDATION_ERROR`、`SHARES_SUM_MISMATCH`、`MEMBER_NOT_IN_GROUP`、`DUPLICATE_PARTICIPANT`、`NOT_ENOUGH_MEMBERS`、`SAME_MEMBER` |
| 429 | 同一帳號登入失敗次數過多（回應附 `Retry-After` 秒數） | `TOO_MANY_LOGIN_ATTEMPTS` |
| 500 | 伺服器未預期的錯誤（訊息附請求編號，細節只記在日誌） | `INTERNAL_ERROR` |

## 健康檢查與日誌

`GET /health` 不需要登入，給部署平台與 CI 判斷服務是否正常：

```json
{
  "status": "ok",
  "version": "0.3.0",
  "uptimeSeconds": 1234.5,
  "database": {"type": "postgresql", "connected": true, "latencyMs": 1.8}
}
```

資料庫以 `SELECT 1` 實際探測；連不上時回 **503**、`status` 為 `error`，並在日誌記一筆 ERROR。

每個請求記一行日誌（編號、來源 IP、method、路徑、狀態碼、耗時），並在回應帶上 `X-Request-ID`，出錯時可用它在日誌裡找到對應的那一行。
帳號因登入失敗被鎖時另記一筆 `paymeback.security` 的 WARNING（只記帳號與來源 IP，不記密碼）：

```
2026-12-21 20:30:13 INFO  paymeback.access | e0a05553 203.0.113.7 GET /health -> 200 2.6ms
2026-12-21 20:30:15 INFO  paymeback.access | 0eca1024 198.51.100.9 POST /auth/login -> 401 224.3ms
2026-12-21 20:30:16 WARNING paymeback.security | 帳號 victim_user 登入失敗 5 次，鎖定 300 秒（來源 198.51.100.9）
2026-12-21 20:30:16 INFO  paymeback.access | fe7a6a13 198.51.100.9 POST /auth/login -> 429 1.7ms
```

程式發生未預期的錯誤時，回應仍是統一格式（`500 INTERNAL_ERROR`，訊息內附請求編號），完整 stack trace 只記在日誌裡。

## 商業規則在程式裡的位置

| 規則 | 內容 | 程式位置 |
|---|---|---|
| BR-01 | 金額為整數元且大於 0 | `app/schemas.py` 的 `Amount` |
| BR-02 | 付款人與分攤者都必須是群組成員 | `SplitService._build_expense` |
| BR-03 | 自訂金額加總必須等於支出金額 | `SplitService._build_expense` |
| BR-04 | 平分尾差依加入順序每人多 1 元 | `services.split_equally` |
| BR-05 | 淨額 = 已付 − 應付 + 付出還款 − 收到還款，總和恆為 0 | `SplitService.compute_balances` |
| BR-06 | 只由負淨額轉給正淨額，筆數 ≤ 非零人數 − 1 | `app/settlement.py` |
| BR-07 | 有紀錄的成員不可移除 | `SplitService.remove_member` |
| BR-08 | 每群組 2～30 人、只支援 TWD | `schemas.MAX_MEMBERS`、`services.CURRENCY` |
| BR-09 | 密碼只存 bcrypt 雜湊，不存明文；帳號不重複、不分大小寫（一律存小寫） | `app/auth.py` 的 `hash_password`、`AuthService.register` |
| BR-10 | 業務端點一律需要有效 token，失敗回 401 | `app/auth.py` 的 `get_current_user` |
| BR-11 | 同一帳號 5 分鐘內登入失敗 5 次，鎖 5 分鐘（回 429） | `app/rate_limit.py` 的 `LoginRateLimiter` |

## 專案結構

```
app/
  main.py          # FastAPI 進入點、掛載 Router、Request 日誌、/health
  config.py        # 環境變數設定（APP_ENV、JWT_SECRET、Token 有效期、日誌）
  schemas.py       # API 輸入／輸出格式（Pydantic，JSON 用 camelCase）
  services.py      # 商業邏輯與商業規則
  auth.py          # 密碼雜湊（bcrypt）、JWT 簽發與驗證、登入依賴
  repository.py    # 資料存取層（Repository 介面，用 SQLAlchemy 存進資料庫）
  user_repository.py  # 帳號（users）的資料存取，給 auth 用
  models.py        # 資料表定義：groups、members、expenses、expense_shares、payments、users
  database.py      # 資料庫連線（DATABASE_URL 切換 SQLite／PostgreSQL）、get_db
  dbtool.py        # Demo 小工具：python -m app.dbtool 印出資料庫內容
  settlement.py    # 最少轉帳演算法（純函式，不依賴 FastAPI）
  errors.py        # 統一錯誤格式
  routers/         # 各資源的 API 端點（含 auth.py）
tests/
  conftest.py         # 共用 fixture：每個測試一個獨立的暫存資料庫；已登入／未登入 client
  test_settlement.py  # 演算法單元測試、隨機測試、暴力法比對
  test_api.py         # API 端到端測試（墾丁情境＋各種錯誤）
  test_database.py    # 資料庫測試（重啟後資料還在、約束條件、DATABASE_URL 切換）
  test_users.py       # 帳號資料表測試
  test_auth.py        # 登入驗證、401 錯誤、Health 與日誌
docs/
  proposal.md      # 提案摘要：需求、商業規則、範圍
  algorithm.md     # 演算法說明
  database.md      # 資料庫設計：ERD、資料表說明、Repository 介面、Demo 步驟
  schema.sql       # PostgreSQL 的 CREATE TABLE（由程式產生）
  testing.md       # 自動化測試：分層、商業規則對應、覆蓋率
  security-operations.md  # 登入驗證流程、安全設計、/health、日誌、Demo 腳本
```

分層：**Router**（收發 HTTP）→ **Service**（商業規則）→ **Repository**（存資料）→ **資料庫**。
Service 只透過 Repository 存取資料，換資料庫時 Service 與 Router 不用改。

## 接下來可以做的事

- [ ] 依課程進度補正式 OpenAPI 規格（可以從 `/openapi.json` 匯出當起點）
- [x] Repository 改用 SQLite／PostgreSQL（見 [docs/database.md](docs/database.md)）
- [ ] Dockerfile 與 GitHub Actions CI（跑 `pytest`）
- [ ] 延伸功能：依份數分攤、結算限制條件、LINE Bot
