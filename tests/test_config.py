"""JWT 金鑰設定：開發與 CI 有預設值；正式環境沒設 JWT_SECRET 要直接報錯。"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.config import _DEV_JWT_SECRET, resolve_jwt_secret

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_uses_jwt_secret_when_set():
    assert resolve_jwt_secret({"JWT_SECRET": "a-very-long-production-secret"}) == "a-very-long-production-secret"


def test_falls_back_to_dev_secret_when_not_production():
    """CI 與本機開發沒設 JWT_SECRET 也要能跑。"""
    assert resolve_jwt_secret({}) == _DEV_JWT_SECRET
    assert resolve_jwt_secret({"APP_ENV": "development"}) == _DEV_JWT_SECRET


@pytest.mark.parametrize("env", [
    {"APP_ENV": "production"},
    {"APP_ENV": "Production"},
    {"APP_ENV": "production", "JWT_SECRET": "   "},
])
def test_production_without_jwt_secret_raises(env):
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        resolve_jwt_secret(env)


def test_production_with_jwt_secret_is_fine():
    env = {"APP_ENV": "production", "JWT_SECRET": "a-very-long-production-secret"}
    assert resolve_jwt_secret(env) == "a-very-long-production-secret"


def _import_app(extra_env):
    env = {k: v for k, v in os.environ.items() if k not in ("APP_ENV", "JWT_SECRET")}
    env.update(extra_env)
    env["PYTHONIOENCODING"] = "utf-8"  # Windows 預設 cp950，錯誤訊息有中文
    return subprocess.run(
        [sys.executable, "-c", "import app.main"],
        cwd=PROJECT_ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
    )


def test_app_refuses_to_start_in_production_without_jwt_secret():
    """實際啟動 App：正式環境沒設 JWT_SECRET 時 import 就失敗，服務起不來。"""
    result = _import_app({"APP_ENV": "production"})
    assert result.returncode != 0
    assert "JWT_SECRET" in result.stderr


def test_app_starts_in_production_with_jwt_secret(tmp_path):
    result = _import_app({
        "APP_ENV": "production",
        "JWT_SECRET": "a-very-long-production-secret",
        "DATABASE_URL": f"sqlite:///{(tmp_path / 'p.db').as_posix()}",
    })
    assert result.returncode == 0, result.stderr
