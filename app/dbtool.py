"""資料庫小工具（Demo 用）：直接看資料庫裡存了什麼。

    python -m app.dbtool              # 印出每張表的資料
    python -m app.dbtool members      # 只看某張表
    python -m app.dbtool --ddl        # 印出 PostgreSQL 的 CREATE TABLE
    python -m app.dbtool --ddl docs/schema.sql   # 寫進檔案（docs/schema.sql 就是這樣產生的）

連的是 DATABASE_URL 指定的資料庫（沒設就是本機 paymeback.db），跟伺服器用同一個。
"""

import argparse
import sys

from sqlalchemy import inspect, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from . import models  # noqa: F401  註冊所有資料表
from .database import Base, create_db_engine, get_database_url

TABLE_ORDER = ["groups", "members", "expenses", "expense_shares", "payments", "users"]


def postgresql_ddl() -> str:
    statements = [
        str(CreateTable(table).compile(dialect=postgresql.dialect())).strip() + ";"
        for table in Base.metadata.sorted_tables
    ]
    header = "-- 由 app/models.py 產生的 PostgreSQL 資料表結構（程式啟動時會自動建表，這份只是給人看的）\n"
    header += "-- 重新產生：python -m app.dbtool --ddl docs/schema.sql\n\n"
    return header + "\n\n".join(statements) + "\n"


def _cell(column: str, value) -> str:
    if column == "password_hash":
        return "（已隱藏）"  # Demo 投影時不要把密碼雜湊秀出來
    return "" if value is None else str(value)


def show_tables(names) -> None:
    url = get_database_url()
    engine = create_db_engine(url)
    existing = set(inspect(engine).get_table_names())
    print(f"資料庫：{engine.url.render_as_string(hide_password=True)}\n")
    with engine.connect() as conn:
        for name in names:
            if name not in existing:
                print(f"== {name}：資料表不存在（先啟動一次伺服器就會建立）\n")
                continue
            table = Base.metadata.tables[name]
            order = [table.c.group_id] if "group_id" in table.c else []
            order += [table.c.seq] if "seq" in table.c else list(table.primary_key.columns)
            rows = conn.execute(select(table).order_by(*order)).all()
            print(f"== {name}（{len(rows)} 筆）")
            columns = [c.name for c in table.columns]
            print(" | ".join(columns))
            for row in rows:
                print(" | ".join(_cell(column, value) for column, value in zip(columns, row)))
            print()
    engine.dispose()


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="看資料庫裡存了什麼")
    parser.add_argument("tables", nargs="*", help=f"只看這幾張表（預設全部）：{', '.join(TABLE_ORDER)}")
    parser.add_argument(
        "--ddl", nargs="?", const="-", metavar="FILE", help="印出 PostgreSQL 的 CREATE TABLE；給檔名就寫進檔案"
    )
    args = parser.parse_args(argv)
    unknown = [name for name in args.tables if name not in TABLE_ORDER]
    if unknown:
        parser.error(f"沒有這張表：{', '.join(unknown)}")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows 終端機印中文不會變亂碼

    if args.ddl == "-":
        print(postgresql_ddl(), end="")
    elif args.ddl:
        with open(args.ddl, "w", encoding="utf-8", newline="\n") as f:
            f.write(postgresql_ddl())
        print(f"已寫入 {args.ddl}")
    else:
        show_tables(args.tables or TABLE_ORDER)


if __name__ == "__main__":
    main()
