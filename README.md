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
- OpenAPI 文件（Swagger UI）＋自動化測試

不包含：使用者登入、真實金流、多幣別、前端 App（詳見 [docs/proposal.md](docs/proposal.md)）。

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

> 如果 PowerShell 不允許執行 `Activate.ps1`，先執行 `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`。

## 用 Swagger UI 跑一次墾丁情境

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

| Method | Endpoint | 功能 | 需求 |
|---|---|---|---|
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
| GET | `/health` | 健康檢查 | — |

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
| 404 | 找不到群組／成員／支出 | `GROUP_NOT_FOUND`、`MEMBER_NOT_FOUND`、`EXPENSE_NOT_FOUND` |
| 409 | 和現有資料衝突 | `GROUP_FULL`、`DUPLICATE_MEMBER_NAME`、`MEMBER_HAS_RECORDS` |
| 422 | 輸入格式錯誤或違反商業規則 | `VALIDATION_ERROR`、`SHARES_SUM_MISMATCH`、`MEMBER_NOT_IN_GROUP`、`DUPLICATE_PARTICIPANT`、`NOT_ENOUGH_MEMBERS`、`SAME_MEMBER` |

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

## 專案結構

```
app/
  main.py          # FastAPI 進入點、掛載 Router
  schemas.py       # API 輸入／輸出格式（Pydantic，JSON 用 camelCase）
  services.py      # 商業邏輯與商業規則
  repository.py    # 資料存取層（Repository 介面，用 SQLAlchemy 存進資料庫）
  user_repository.py  # 帳號（users）的資料存取，給 auth 用
  models.py        # 資料表定義：groups、members、expenses、expense_shares、payments、users
  database.py      # 資料庫連線（DATABASE_URL 切換 SQLite／PostgreSQL）、get_db
  dbtool.py        # Demo 小工具：python -m app.dbtool 印出資料庫內容
  settlement.py    # 最少轉帳演算法（純函式，不依賴 FastAPI）
  errors.py        # 統一錯誤格式
  routers/         # 各資源的 API 端點
tests/
  test_settlement.py  # 演算法單元測試、隨機測試、暴力法比對
  test_api.py         # API 端到端測試（墾丁情境＋各種錯誤）
  conftest.py         # 共用 fixture：每個測試一個獨立的暫存資料庫
  test_database.py    # 資料庫測試（重啟後資料還在、約束條件、DATABASE_URL 切換）
  test_users.py       # 帳號資料表測試
docs/
  proposal.md      # 提案摘要：需求、商業規則、範圍
  algorithm.md     # 演算法說明
  database.md      # 資料庫設計：ERD、資料表說明、Repository 介面、Demo 步驟
  schema.sql       # PostgreSQL 的 CREATE TABLE（由程式產生）
```

分層：**Router**（收發 HTTP）→ **Service**（商業規則）→ **Repository**（存資料）→ **資料庫**。
Service 只透過 Repository 存取資料，換資料庫時 Service 與 Router 不用改。

## 接下來可以做的事

- [ ] 依課程進度補正式 OpenAPI 規格（可以從 `/openapi.json` 匯出當起點）
- [x] Repository 改用 SQLite／PostgreSQL（見 [docs/database.md](docs/database.md)）
- [ ] Dockerfile 與 GitHub Actions CI（跑 `pytest`）
- [ ] 延伸功能：依份數分攤、結算限制條件、LINE Bot
