# 部署說明 Deployment

## 1. Docker

本機需先啟動 Docker（Docker Desktop 或 Colima）。

```bash
# Build image
docker build -t paymeback .

# 預設埠號 8000
docker run -d --name pmb -p 8000:8000 paymeback
curl -i localhost:8000/health          # 200 {"status":"ok",...}
curl -s -o /dev/null -w "%{http_code}" localhost:8000/docs   # 200

# 自訂 PORT（模擬 Render 指定埠號）
docker run -d --name pmb2 -e PORT=10000 -p 10000:10000 paymeback
curl localhost:10000/health

# 清理
docker rm -f pmb pmb2
```

容器以非 root 使用者 `appuser` 執行（`docker exec pmb whoami` → `appuser`）。
啟動埠號讀環境變數 `PORT`，未設定時預設 8000。

## 2. CI（GitHub Actions）

Workflow：`.github/workflows/ci.yml`

**觸發條件**：push 到任何分支、發 pull request。

| Job | 依賴 | 做什麼 |
|---|---|---|
| `test` | — | Python 3.12，安裝 `requirements.txt`，執行 `python -m pytest -q` |
| `docker` | `test` 通過才跑 | `docker build` → `docker run` → 每秒 `curl /health`，最多 20 次；失敗時印出 `docker logs` 並讓 job 失敗 |

**為什麼 CI 用 SQLite、不碰正式資料庫**

- CI 不設定 `DATABASE_URL`，程式自動退回 `sqlite:///./paymeback.db`，每次都是乾淨、隔離的資料庫，測試結果可重現。
- 正式資料庫（Neon）的密碼不放進 GitHub Secrets：PR 可能來自任何分支，測試程式碼若誤寫或被惡意修改，可能讀出或破壞正式資料。
- 測試不會因為外部網路或資料庫狀態失敗，紅叉只代表程式本身有問題。

## 3. Deployment

```
GitHub (main) ──▶ Render Web Service ──▶ Neon PostgreSQL
                  Docker runtime
                  Region: Singapore
                  Plan: Free
```

**環境變數**（只能設定在 Render 的 Environment 頁面，不可 commit 進 repo）

| 變數 | 用途 |
|---|---|
| `APP_ENV` | 執行環境標記，正式環境設 `production`；設了 `production` 卻沒設 `JWT_SECRET` 時服務會拒絕啟動 |
| `DATABASE_URL` | Neon PostgreSQL 連線字串（`postgresql://...?sslmode=require`）；未設定則用 SQLite |
| `JWT_SECRET` | 簽發／驗證 JWT 的密鑰，正式環境必須設定強隨機值 |

`PORT` 由 Render 自動提供，不需手動設定。範例欄位見 `.env.example`。

**Render 設定**

- Health Check Path：`/health`
- Production URL：<https://paymeback.onrender.com>
- Swagger URL：<https://paymeback.onrender.com/docs>

## 4. Known limits

- Render 免費方案閒置 15 分鐘會休眠，下一個請求要等 30–50 秒喚醒。
- Image 目前包含 `pytest`、`httpx`：`requirements.txt` 尚未拆出 dev 依賴，正式 image 會多帶測試套件。
