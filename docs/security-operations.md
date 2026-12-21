# 登入驗證與維運 Security & Operations

## 1. 登入驗證流程

```mermaid
sequenceDiagram
    participant C as Client
    participant A as /auth
    participant G as 業務 API（/groups ...）
    participant DB as users 資料表

    C->>A: POST /auth/register {username, password}
    A->>A: bcrypt 雜湊密碼（每個帳號不同 salt）
    A->>DB: 存 username + password_hash
    A-->>C: 201 {id, username}

    C->>A: POST /auth/login {username, password}
    A->>DB: 依 username 查 password_hash
    A->>A: bcrypt 比對
    A-->>C: 200 {accessToken, tokenType: "bearer", expiresIn: 3600}

    C->>G: GET /groups/{id}  Authorization: Bearer <token>
    G->>G: 驗證 JWT 簽章與有效期限，取出 sub（user id）
    G->>DB: 確認使用者存在
    G-->>C: 200 群組資料
```

## 2. 哪些端點需要登入

| 需要 token | 不需要 token |
|---|---|
| `/groups/**`、`/settlements/calculate`、`/auth/me` | `/auth/register`、`/auth/login`、`/health`、`/docs`、`/openapi.json` |

`/health` 與 `/docs` 刻意開放：Render 的健康檢查、CI 的容器檢查、Demo 開 Swagger 都不能被 token 擋住。

保護方式是在 `app/main.py` 掛 router 時一次加上 `dependencies=[Depends(get_current_user)]`，
不用在每個端點各寫一次，也不會漏掉之後新增的端點。

## 3. 安全設計決策

| 決策 | 為什麼 |
|---|---|
| 密碼用 **bcrypt** 雜湊，不存明文 | bcrypt 刻意很慢（一次約 0.2 秒），暴力破解成本高；每個帳號自動帶不同 salt，同密碼雜湊也不同 |
| 帳號**不分大小寫**，一律存成小寫 | 避免 `GgyyUser`、`ggyyuser` 變成兩個帳號，也避免 Demo 時大小寫打錯就登不進去 |
| 帳號不存在與密碼錯誤回**同一個錯誤碼**，而且**花一樣的時間** | 避免攻擊者靠錯誤訊息或回應時間差，探測哪些帳號存在。帳號不存在時也會拿假雜湊跑一次 bcrypt（實測 240ms 對 244ms） |
| JWT（HS256），`sub` 放 user id，有效期 60 分鐘 | 伺服器不用存 session，重啟後舊 token 仍有效；有效期限制 token 外洩的影響時間 |
| 驗 token 後**再查一次使用者是否存在** | 簽章正確但帳號已刪除的 token 也會被擋下 |
| 金鑰讀環境變數 `JWT_SECRET` | 金鑰不進版控。沒設時開發與 CI 用預設值；**`APP_ENV=production` 卻沒設時服務直接起不來**，不會帶著不安全的金鑰上線 |
| 密碼限制 8 字以上、72 bytes 以內 | bcrypt 只處理前 72 bytes，超過直接拒絕，不默默截斷（中文一字 3 bytes，所以看 bytes 不看字數） |
| 401 依 HTTP 規範附 `WWW-Authenticate: Bearer` | 讓客戶端知道要用 Bearer token |
| **同一帳號 5 分鐘內登入失敗 5 次，鎖 5 分鐘**（回 429 並附 `Retry-After`） | 擋住對單一帳號大量猜密碼。鎖住期間密碼正確也擋、且不跑 bcrypt（不讓人拿來耗 CPU）；不存在的帳號也照算，否則「會被鎖」就等於「帳號存在」；登入成功即清零 |

### 401 錯誤碼

| 錯誤碼 | 什麼時候 |
|---|---|
| `UNAUTHORIZED` | 沒帶 `Authorization` header |
| `INVALID_TOKEN` | token 格式錯、簽章不對（偽造），或對應的使用者不存在 |
| `TOKEN_EXPIRED` | token 過期 |
| `INVALID_CREDENTIALS` | 登入時帳號或密碼錯誤 |

另有 **429 `TOO_MANY_LOGIN_ATTEMPTS`**：登入失敗次數過多，回應 header `Retry-After` 為還要等幾秒。

> 失敗紀錄存在單一伺服器的記憶體，重啟後清空、多台伺服器不共用。本專案在 Render 只跑一台，足以擋下單純的暴力猜測；要跨機器時應改存資料庫或 Redis。另外以帳號為單位鎖定，代表別人可以故意打錯密碼讓某個帳號暫時登不進去，鎖定只有 5 分鐘以降低影響。

## 4. 健康檢查 `/health`

```json
{
  "status": "ok",
  "version": "0.3.0",
  "uptimeSeconds": 0.9,
  "database": {"type": "sqlite", "connected": true, "latencyMs": 0.3}
}
```

| 欄位 | 用途 |
|---|---|
| `status` | `ok` 或 `error` |
| `version` | 確認部署上去的是哪個版本 |
| `uptimeSeconds` | 服務啟動多久；數字突然歸零代表剛重啟過（例如 Render 免費方案休眠後喚醒） |
| `database.connected` | 實際對資料庫下 `SELECT 1` 的結果 |
| `database.latencyMs` | 資料庫回應時間，變慢時可以及早發現 |

資料庫連不上時回 **HTTP 503**，並在日誌記一筆 ERROR。Render 與 CI 只看狀態碼就能判斷服務是否健康。

## 5. Request 日誌

每個請求記一行（編號、來源 IP、method、路徑、狀態碼、耗時），回應 header 帶 `X-Request-ID`。
帳號因登入失敗被鎖時，另記一筆 `paymeback.security` 的 **WARNING**：

```
2026-12-21 20:30:13 INFO  paymeback.access | e0a05553 203.0.113.7 GET /health -> 200 2.6ms
2026-12-21 20:30:15 INFO  paymeback.access | 0eca1024 198.51.100.9 POST /auth/login -> 401 224.3ms
2026-12-21 20:30:16 WARNING paymeback.security | 帳號 victim_user 登入失敗 5 次，鎖定 300 秒（來源 198.51.100.9）
2026-12-21 20:30:16 INFO  paymeback.access | fe7a6a13 198.51.100.9 POST /auth/login -> 429 1.7ms
```

（以上為實際以 uvicorn 啟動後的輸出。登入約 220ms 是 bcrypt 刻意放慢的結果，其他請求都在 15ms 以內。）

| 設計 | 說明 |
|---|---|
| 來源 IP 取 `X-Forwarded-For` 的第一個 | Render 前面有代理伺服器，直接看連線來源只會看到代理。這個 header 客戶端可以偽造，所以**只拿來記日誌，不拿來做安全判斷**；並過濾掉換行等字元，避免有人塞假的日誌行 |
| 安全事件只記帳號與 IP | 絕不記密碼或 token（實機日誌搜尋過，0 筆） |
| 關掉 uvicorn 自己的 access log | 我們的日誌已經包含它的資訊（IP、路徑、狀態碼），再加上編號與耗時；不關的話每個請求會出現兩次 |

**怎麼用來追錯**：使用者回報「剛剛出錯了」時，請他提供回應裡的 `X-Request-ID`（例如 `835fd68f`），
在 Render 的 Logs 頁面搜尋這 8 個字，就能找到那一次請求的路徑、狀態碼與耗時。
程式發生未預期的錯誤時，日誌以 ERROR 記下完整 stack trace；回應則維持統一格式
`{"error": {"code": "INTERNAL_ERROR", "message": "…請提供編號 e05baf9e"}}`，不把內部錯誤細節給客戶端，
但附上編號讓使用者回報。

## 6. 環境變數

| 變數 | 預設 | 說明 |
|---|---|---|
| `APP_ENV` | `development` | 設 `production` 時強制要求 `JWT_SECRET` |
| `JWT_SECRET` | 開發用預設值 | JWT 簽章金鑰，正式環境必設 |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | token 有效分鐘數 |
| `LOGIN_MAX_ATTEMPTS` | `5` | 同一帳號在鎖定時間內允許登入失敗的次數 |
| `LOGIN_LOCKOUT_SECONDS` | `300` | 計算失敗次數的時間範圍，也是鎖住的秒數 |
| `LOG_LEVEL` | `INFO` | 日誌等級 |

產生正式環境金鑰：

```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

## 7. Demo 腳本（B 的段落）

在 Swagger UI（`/docs`）操作，事先準備好以下 JSON。

| 步驟 | 操作 | 預期結果 | 要講的重點 |
|---|---|---|---|
| 1 | 開 `/health` | 200，`database.connected: true` | 不用登入；Render 用它判斷服務健康 |
| 2 | **不按 Authorize**，直接 `GET /groups/{任意 id}` | **401 `UNAUTHORIZED`** | ← 規範要求的「錯誤情況」 |
| 3 | `POST /auth/register` | 201，回應裡**沒有密碼** | 密碼只存 bcrypt 雜湊 |
| 4 | `POST /auth/login`，故意打錯密碼 | 401 `INVALID_CREDENTIALS` | 帳號不存在也回一樣的錯誤 |
| 5 | `POST /auth/login`，正確密碼 | 200，複製 `accessToken` | JWT，60 分鐘有效 |
| 6 | 右上角 **Authorize** 貼上 token | — | 之後交給 D 跑分帳流程 |
| 7 | （D 跑完後）`GET /groups/00000000-0000-0000-0000-000000000000` | 404 `GROUP_NOT_FOUND` | 備用的第二種錯誤情況 |
| 8 | 開 Render 的 Logs | 看到剛才每一步的日誌 | 用 `X-Request-ID` 追查單一請求 |

```json
{"username": "ggyy_demo", "password": "Passw0rd!123"}
```

```json
{"username": "ggyy_demo", "password": "WrongPass999"}
```

> 正式環境的資料庫不會清空，第二次 Demo 時 `register` 會回 409 `USERNAME_TAKEN`。
> 當天換一個帳號名稱（例如 `ggyy_demo2`），或者直接從步驟 4 開始。
