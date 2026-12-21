# 資料庫設計（PayMeBack）

資料用 **SQLAlchemy 2.0** 存進資料庫，用環境變數 `DATABASE_URL` 切換：

| 環境 | DATABASE_URL | 說明 |
|---|---|---|
| 本機開發（預設） | 不用設，等於 `sqlite:///./paymeback.db` | 資料存在專案資料夾的 `paymeback.db` |
| 正式環境（Neon） | Neon 給的 `postgresql://...?sslmode=require` 直接貼 | 自動改成 `postgresql+psycopg://`；沒寫 `sslmode` 會自動補 `sslmode=require` |
| CI | 不用設 | 用 SQLite，不需要另外架資料庫 |
| 自動化測試 | 每個測試各自的暫存 SQLite 檔 | `tests/conftest.py` 的 fixture，不會碰到你本機的資料，也不看 `DATABASE_URL` |

伺服器啟動時會自動建立還不存在的資料表（`Base.metadata.create_all`），不用手動跑 SQL。

相關檔案：

| 檔案 | 內容 |
|---|---|
| `app/database.py` | 連線設定、讀 `DATABASE_URL`、`Database` 類別、FastAPI 依賴 `get_db` |
| `app/models.py` | 6 張資料表的定義（SQLAlchemy ORM） |
| `app/repository.py` | 分帳資料的 Repository：Service 存取資料只透過這裡 |
| `app/user_repository.py` | 帳號（users）的 Repository，給 auth 用 |
| `tests/conftest.py` | 測試共用 fixture：每個測試一個獨立的暫存資料庫 |
| `app/dbtool.py` | Demo 用小工具：直接印出資料庫內容 |
| `docs/schema.sql` | PostgreSQL 的 `CREATE TABLE`（由程式產生，給人看的） |

## ERD

```mermaid
erDiagram
    groups ||--o{ members : "有成員"
    groups ||--o{ expenses : "有支出"
    groups ||--o{ payments : "有還款"
    members ||--o{ expenses : "付款人 payer_id"
    expenses ||--|{ expense_shares : "分攤明細"
    members ||--o{ expense_shares : "分攤者 member_id"
    members ||--o{ payments : "付錢 from_member_id"
    members ||--o{ payments : "收錢 to_member_id"

    groups {
        string id PK "UUID"
        string name "群組名稱"
        string currency "固定 TWD"
        timestamptz created_at
        int next_member_no "下一個成員編號"
        int next_expense_no "下一個支出編號"
        int next_payment_no "下一個還款編號"
    }
    members {
        string group_id PK, FK "→ groups.id"
        string id PK "m1, m2…"
        int seq UK "加入順序"
        string name UK "同群組不可同名"
    }
    expenses {
        string group_id PK, FK "→ groups.id"
        string id PK "e1, e2…"
        int seq UK "建立順序"
        string description
        string payer_id FK "→ members"
        int amount "> 0，整數元"
        string split_type "equal / custom"
        timestamptz created_at
    }
    expense_shares {
        string group_id PK, FK
        string expense_id PK, FK "→ expenses"
        string member_id PK, FK "→ members"
        int amount ">= 0"
    }
    payments {
        string group_id PK, FK "→ groups.id"
        string id PK "p1, p2…"
        int seq UK "建立順序"
        string from_member_id FK "→ members，付錢的人"
        string to_member_id FK "→ members，收錢的人"
        int amount "> 0"
        string note "備註，可空白"
        timestamptz created_at
    }
    users {
        int id PK "自動編號"
        string username UK "登入帳號，不可重複"
        string password_hash "只存雜湊"
        timestamptz created_at
    }
```

> `users` 是登入帳號，和分帳的 `members` 刻意分開、目前沒有關聯（見下方設計決策 7）。
>
> 圖上的 `PK` 主鍵、`FK` 外鍵、`UK` 唯一鍵。`members`、`expenses`、`payments` 的外鍵都包含 `group_id`（例如 `expenses.(group_id, payer_id) → members.(group_id, id)`）。

## 資料表說明

| 資料表 | 一列代表 | 主鍵 | 重點 |
|---|---|---|---|
| `groups` | 一個分帳群組 | `id`（UUID） | UUID 不能被猜到（NFR 安全性）；`next_*_no` 記錄下一個要配發的編號 |
| `members` | 群組裡的一位成員 | `(group_id, id)` | `seq` 是加入順序（平分尾差 BR-04 要用）；`(group_id, name)` 唯一 |
| `expenses` | 一筆支出 | `(group_id, id)` | `amount > 0`；`split_type` 只能是 `equal`／`custom` |
| `expense_shares` | 某筆支出裡某人應分攤的金額 | `(group_id, expense_id, member_id)` | 支出與成員的**多對多**關聯表；同一人在同一筆支出只能出現一次 |
| `payments` | 一筆還款 | `(group_id, id)` | `amount > 0`；`from_member_id <> to_member_id` |
| `users` | 一個登入帳號 | `id`（自動編號） | `username` 唯一；只存 `password_hash`，不存明碼 |

## 設計決策（簡報可以講的點）

1. **為什麼要 `expense_shares` 這張表？**
   一筆支出有好幾個分攤者，一個成員也會分攤好幾筆支出，是多對多關係，所以拆成關聯表。
   自訂金額（custom）時每個人的金額不同，也剛好存在這裡。

2. **為什麼主鍵是 `(group_id, id)`？**
   API 上的成員 ID 是 `m1`、`m2`，只在同一個群組內唯一。複合主鍵讓 API 的 ID 直接存進資料庫，不用再轉換。
   而且外鍵也帶著 `group_id`，**資料庫本身就保證付款人、分攤者、還款雙方都是同一個群組的成員**（BR-02），就算程式漏檢查也存不進去。

3. **商業規則在資料庫也有一道防線**

   | 規則 | 資料庫約束 |
   |---|---|
   | BR-01 金額 > 0 | `CHECK (amount > 0)`（分攤金額 `>= 0`，因為 1 元 3 人分會分到 0 元） |
   | BR-02 必須是群組成員 | 帶 `group_id` 的複合外鍵 |
   | BR-07 有紀錄的成員不可刪 | 外鍵：還有支出／分攤／還款指向他時，`DELETE` 會被拒絕 |
   | 成員不可同名 | `UNIQUE (group_id, name)` |
   | 不能自己還自己 | `CHECK (from_member_id <> to_member_id)` |

   Service 會先檢查並回傳清楚的錯誤訊息；資料庫約束是最後一道防線。

4. **金額用整數**：新台幣以「元」為單位，用 `INTEGER` 不會有浮點誤差。

5. **刪掉的 ID 不會被重複使用**：`groups.next_member_no` 等欄位記錄下一個編號，m6 刪掉後新成員是 m7，不會讓舊的 m6 被誤認。
   配發編號時會鎖住該群組那一列（PostgreSQL 的 `SELECT ... FOR UPDATE`），兩個請求同時新增也不會拿到同一個編號。

6. **時間一律存 UTC**：PostgreSQL 用 `TIMESTAMP WITH TIME ZONE`；SQLite 不存時區，讀出來時程式統一補上 UTC。

7. **帳號（users）和成員（members）分開**：成員只是群組裡的一個名字（小明、小華），不一定有帳號；
   帳號是登入用的。兩者分開，auth 改動不會影響分帳邏輯。之後如果要「列出我參加的群組」，
   再在 `members` 加一個可空的 `user_id` 外鍵即可。

## 給其他程式用的介面

### 分帳資料：`SqlAlchemyRepository`（`app/repository.py`）

Service 和其他程式**只透過 `SqlAlchemyRepository` 存取分帳資料**，不要直接寫 SQL 或碰 `app/models.py` 的類別。
回傳的都是 `app/repository.py` 上方定義的 dataclass：`Group`、`Member`、`Expense`、`Payment`。
每個方法都是一個獨立的交易：成功就 commit，出錯就整筆 rollback。

```python
from app.repository import SqlAlchemyRepository

repo = SqlAlchemyRepository()                     # 讀 DATABASE_URL；也可以 SqlAlchemyRepository("sqlite:///./x.db")
group = repo.create_group("墾丁出遊", "TWD", ["小明", "小華", "小美"])
repo.add_expense(group.id, description="晚餐", payer_id="m1", amount=900,
                 split_type="equal", shares={"m1": 300, "m2": 300, "m3": 300})
repo.list_expenses(group.id)                      # [Expense(id="e1", ...)]
```

| 方法 | 回傳 | 說明 |
|---|---|---|
| `create_group(name, currency, member_names)` | `Group` | 建群組並依序加入成員 m1、m2…，全部成功才存 |
| `get_group(group_id)` | `Group` 或 `None` | 含成員（`group.members` 是依加入順序的 dict） |
| `add_member(group_id, name)` | `Member` | 配發下一個成員 ID |
| `delete_member(group_id, member_id)` | `bool` | 有刪到回傳 `True`；還有紀錄會丟 `IntegrityError` |
| `member_has_records(group_id, member_id)` | `bool` | 是否出現在支出、分攤或還款裡（BR-07） |
| `add_expense(group_id, *, description, payer_id, amount, split_type, shares)` | `Expense` | `shares` 是 `{member_id: 金額}`，由 Service 算好 |
| `get_expense(group_id, expense_id)` | `Expense` 或 `None` | |
| `list_expenses(group_id)` | `List[Expense]` | 依建立順序；`shares` 依成員加入順序 |
| `replace_expense(group_id, expense_id, *, ...)` | `Expense` 或 `None` | 整筆取代（ID、建立時間不變） |
| `delete_expense(group_id, expense_id)` | `bool` | 分攤明細一起刪 |
| `add_payment(group_id, *, from_member_id, to_member_id, amount, note=None)` | `Payment` | 配發下一個還款 ID |
| `list_payments(group_id)` | `List[Payment]` | 依建立順序 |

注意事項：

- Repository **不檢查商業規則**（例如人數上限、分攤加總），那是 `app/services.py` 的工作。
- Service 做「先檢查再寫入」時要包在 `with repo.lock:` 裡，同一個 process 內才不會同時通過檢查。
- 要新增欄位或資料表：改 `app/models.py`，再跑 `python -m app.dbtool --ddl docs/schema.sql` 更新文件。
  ⚠️ `create_all` 只會建「還不存在」的表，**不會改已經存在的表**。本機改了結構就刪掉 `paymeback.db` 重來；正式環境要改結構時再導入 Alembic。

### 帳號：`UserRepository`（`app/user_repository.py`）

App 裡已經建好一個：`request.app.state.user_repo`。只負責存取，雜湊密碼、發 token 是 auth 那層的事。

| 方法 | 回傳 | 說明 |
|---|---|---|
| `create_user(username, password_hash)` | `User` | username 重複丟 `UsernameTaken` |
| `get_user(user_id)` | `User` 或 `None` | |
| `get_user_by_username(username)` | `User` 或 `None` | 登入時用 |

### 直接拿 Session：`get_db`（`app/database.py`）

不想走 Repository、要自己下查詢時（例如新的 router）：

```python
from fastapi import Depends
from sqlalchemy.orm import Session
from app.database import get_db

@router.get("/me")
def me(db: Session = Depends(get_db)):
    ...              # 寫入後記得 db.commit()；請求結束會自動關閉
```

連線放在 `app.state.database`（`Database` 類別），每個 App 各自一個，所以測試之間不會共用資料庫。

### 測試隔離（`tests/conftest.py`）

每個測試都有自己的暫存 SQLite 檔，測試之間不會互相污染。在測試函式參數寫上名字就能用：

| fixture | 是什麼 |
|---|---|
| `client` | `TestClient`，已經建好資料表 |
| `app` | 還沒啟動的 FastAPI App（要自己加測試用路由時用） |
| `db_session` | 直接操作資料庫的 Session |
| `db_url` | 這個測試專用的資料庫網址 |

需要時也可以用 `Database(url).create_tables()`／`drop_tables()` 自己建、清資料表。

## Demo：證明資料真的存進資料庫

**方法一：重啟伺服器，資料還在**

```powershell
uvicorn app.main:app
```

1. 打開 <http://127.0.0.1:8000/docs>，`POST /groups` 建一個群組、新增幾筆支出，記下群組 `id`
2. 在終端機按 `Ctrl+C` 關掉伺服器，再執行一次 `uvicorn app.main:app`
3. `GET /groups/{group_id}/balances` → 資料都還在（以前存在記憶體時，這裡會是 404）

**方法二：直接開資料庫查**

```powershell
python -m app.dbtool
```

會印出 6 張表的內容（`python -m app.dbtool expense_shares` 只看一張；`users` 的密碼雜湊會隱藏）。
想用圖形介面展示，可以用 [DB Browser for SQLite](https://sqlitebrowser.org/) 打開專案資料夾裡的 `paymeback.db`。

`GET /health` 會真的對資料庫跑 `SELECT 1`，並顯示目前接的是哪種資料庫：
`{"status": "ok", "database": {"type": "sqlite", "connected": true}}`（接 Neon 時 `type` 是 `postgresql`；連不上回 503）。

## 正式環境用 PostgreSQL

```powershell
$env:DATABASE_URL = "postgresql://帳號:密碼@ep-xxx.neon.tech/neondb?sslmode=require"
uvicorn app.main:app
```

- Neon 後台給的連線字串直接貼上就好，程式會自動改成 `postgresql+psycopg://`
- 網址沒寫 `sslmode` 會自動補 `sslmode=require`；本機自己架、沒有 SSL 的 PostgreSQL 請明寫 `?sslmode=disable`
- 驅動是 `psycopg`（v3），已寫在 `requirements.txt`
- 密碼不要寫進程式或 commit 進 Git，用平台的環境變數設定
