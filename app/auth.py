"""登录 / 注册 / 会话 / 用户管理。"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta
from typing import Any

from .db import get_conn

SESSION_COOKIE = "photohub_sid"
SESSION_DAYS = 14
PBKDF2_ROUNDS = 120_000

USER_ROLES = {
    "admin": {"label": "管理员", "desc": "全部权限，可管理用户"},
    "viewer": {"label": "只读成员", "desc": "仅查看与下载"},
}

PERM_MATRIX = {
    "admin": {"view": 1, "export": 1, "import": 1, "edit": 1, "compare": 1, "manage": 1},
    "editor": {"view": 1, "export": 1, "import": 1, "edit": 1, "compare": 1, "manage": 0},
    "viewer": {"view": 1, "export": 1, "import": 0, "edit": 0, "compare": 0, "manage": 0},
}

_SEED_USERS = [
    ("hujp", "胡锦平", "UI 设计部", "admin", "local"),
    ("chenzy", "陈志远", "摄像头调试", "editor", "local"),
    ("liuxw", "刘晓雯", "摄像头调试", "editor", "local"),
    ("zhangm", "张明", "测试组", "editor", "local"),
    ("wangh", "王海", "测试组", "viewer", "local"),
    ("zhaoq", "赵倩", "项目管理", "viewer", "local"),
    ("sung", "孙工", "供应商", "viewer", "local"),
    ("zhoul", "周琳", "摄像头调试", "editor", "local"),
]


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    dig = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), PBKDF2_ROUNDS
    )
    return f"pbkdf2${PBKDF2_ROUNDS}${salt}${dig.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, rounds, salt, hexdig = stored.split("$", 3)
        if algo != "pbkdf2":
            return False
        dig = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt.encode("utf-8"), int(rounds)
        )
        return hmac.compare_digest(dig.hex(), hexdig)
    except Exception:
        return False


def _public_user(row: Any) -> dict[str, Any]:
    r = dict(row)
    return {
        "id": f"U{int(r['id']):03d}" if isinstance(r["id"], int) else str(r["id"]),
        "uid": int(r["id"]),
        "account": r["account"],
        "name": r["name"],
        "dept": r.get("dept") or "",
        "role": r.get("role") or "viewer",
        "role_label": USER_ROLES.get(r.get("role") or "", {}).get("label", r.get("role")),
        "source": r.get("source") or "local",
        "status": r.get("status") or "正常",
        "last": r.get("last_login") or "",
        "created_at": r.get("created_at") or "",
    }


def ensure_auth_tables() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                dept TEXT NOT NULL DEFAULT '',
                role TEXT NOT NULL DEFAULT 'viewer',
                source TEXT NOT NULL DEFAULT 'local',
                status TEXT NOT NULL DEFAULT '正常',
                last_login TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
            CREATE INDEX IF NOT EXISTS idx_users_account ON users(account);
            """
        )
        n = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if int(n) == 0:
            for account, name, dept, role, source in _SEED_USERS:
                status = "停用" if account == "sung" else "正常"
                conn.execute(
                    """
                    INSERT INTO users (account, name, password_hash, dept, role, source, status, last_login)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        account,
                        name,
                        hash_password("123456"),
                        dept,
                        role,
                        source,
                        status,
                        "2026-11-27 17:52" if account == "hujp" else "",
                    ),
                )
        conn.commit()


def list_users() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM users ORDER BY id"
        ).fetchall()
    return [_public_user(r) for r in rows]


def get_user_by_id(user_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return _public_user(row) if row else None


def get_user_by_account(account: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE account = ?", (account.strip(),)
        ).fetchone()
    return _public_user(row) if row else None


def register_user(
    account: str,
    password: str,
    name: str,
    dept: str = "",
    role: str = "viewer",
) -> dict[str, Any]:
    account = (account or "").strip().lower()
    name = (name or "").strip()
    password = password or ""
    if not account or len(account) < 2:
        raise ValueError("账号至少 2 个字符")
    if not name:
        raise ValueError("姓名不能为空")
    if len(password) < 4:
        raise ValueError("密码至少 4 位")
    if role not in USER_ROLES:
        role = "viewer"
    with get_conn() as conn:
        exists = conn.execute(
            "SELECT 1 FROM users WHERE account = ?", (account,)
        ).fetchone()
        if exists:
            raise ValueError("账号已存在")
        cur = conn.execute(
            """
            INSERT INTO users (account, name, password_hash, dept, role, source, status)
            VALUES (?, ?, ?, ?, ?, 'local', '正常')
            """,
            (account, name, hash_password(password), (dept or "").strip(), role),
        )
        uid = int(cur.lastrowid)
        conn.commit()
    return get_user_by_id(uid)  # type: ignore[return-value]


def _issue_session(conn, user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    expires = (datetime.now() + timedelta(days=SESSION_DAYS)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    conn.execute(
        "INSERT INTO sessions (token, user_id, expires_at) VALUES (?, ?, ?)",
        (token, user_id, expires),
    )
    conn.execute(
        "UPDATE users SET last_login = ? WHERE id = ?",
        (_now(), user_id),
    )
    return token


def login_user(account: str, password: str) -> tuple[dict[str, Any], str]:
    account = (account or "").strip().lower()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE account = ?", (account,)
        ).fetchone()
        if not row:
            raise ValueError("账号或密码错误")
        if (row["status"] or "") == "停用":
            raise ValueError("账号已停用")
        if not verify_password(password or "", row["password_hash"]):
            raise ValueError("账号或密码错误")
        token = _issue_session(conn, int(row["id"]))
        conn.commit()
    user = get_user_by_id(int(row["id"]))
    assert user
    return user, token


def switch_user(user_id: int) -> tuple[dict[str, Any], str]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            raise LookupError("用户不存在")
        if (row["status"] or "") == "停用":
            raise ValueError("账号已停用")
        token = _issue_session(conn, int(row["id"]))
        conn.commit()
    user = get_user_by_id(int(row["id"]))
    assert user
    return user, token


def logout_token(token: str | None) -> None:
    if not token:
        return
    with get_conn() as conn:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
        conn.commit()


def user_from_token(token: str | None) -> dict[str, Any] | None:
    if not token:
        return None
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT u.*, s.expires_at
            FROM sessions s JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()
        if not row:
            return None
        if str(row["expires_at"]) < _now():
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            conn.commit()
            return None
        if (row["status"] or "") == "停用":
            return None
    return _public_user(row)


def update_user(
    user_id: int,
    *,
    role: str | None = None,
    status: str | None = None,
    name: str | None = None,
    dept: str | None = None,
    password: str | None = None,
) -> dict[str, Any]:
    changes: dict[str, str] = {}
    if password:
        if len(password) < 4:
            raise ValueError("密码至少 4 位")
        changes["password_hash"] = hash_password(password)
    if role is not None:
        if role not in USER_ROLES:
            raise ValueError("无效角色")
        changes["role"] = role
    if status is not None:
        if status not in ("正常", "停用"):
            raise ValueError("无效状态")
        changes["status"] = status
    if name is not None:
        name = name.strip()
        if not name:
            raise ValueError("姓名不能为空")
        changes["name"] = name
    if dept is not None:
        changes["dept"] = dept.strip()
    if not changes:
        raise ValueError("没有要更新的字段")
    set_sql = ", ".join(f"{k} = ?" for k in changes)
    with get_conn() as conn:
        if ("role" in changes and changes["role"] != "admin") or changes.get("status") == "停用":
            _guard_last_admin(conn, user_id)
        cur = conn.execute(
            f"UPDATE users SET {set_sql} WHERE id = ?",
            (*changes.values(), user_id),
        )
        if cur.rowcount == 0:
            raise LookupError("用户不存在")
        if password:  # 改密码后旧登录失效
            conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        if status == "停用":
            conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        conn.commit()
    user = get_user_by_id(user_id)
    assert user
    return user


def _guard_last_admin(conn, user_id: int) -> None:
    row = conn.execute("SELECT role, status FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row or row["role"] != "admin" or row["status"] != "正常":
        return
    n = conn.execute(
        "SELECT COUNT(*) FROM users WHERE role='admin' AND status='正常' AND id != ?", (user_id,)
    ).fetchone()[0]
    if int(n) == 0:
        raise ValueError("至少要保留一个可用的管理员")


def delete_user(user_id: int, acting_id: int) -> None:
    if user_id == acting_id:
        raise ValueError("不能删除自己")
    with get_conn() as conn:
        if not conn.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone():
            raise LookupError("用户不存在")
        _guard_last_admin(conn, user_id)
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        conn.commit()


def change_password(user_id: int, new: str, old: str | None = None) -> None:
    """已登录用户改自己的密码：不必校验旧密码（防止忘记旧密码无法自助重置）。"""
    if len(new) < 4:
        raise ValueError("新密码至少 4 位")
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            raise ValueError("用户不存在")
        # 兼容旧前端若仍传 old：有传才校验；不传则直接覆盖
        if old:
            stored = conn.execute(
                "SELECT password_hash FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if not stored or not verify_password(old, stored["password_hash"]):
                raise ValueError("旧密码不对")
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (hash_password(new), user_id),
        )
        conn.commit()


def create_local_user(
    account: str, name: str, password: str, dept: str = "", role: str = "viewer"
) -> dict[str, Any]:
    return register_user(account, password, name, dept=dept, role=role)


def erp_config() -> dict[str, str]:
    """保留接口兼容；前端已不再展示 ERP 对接页。"""
    return {
        "name": "",
        "url": "",
        "map": "",
        "schedule": "",
        "lastSync": "",
        "linked": "未接入",
    }


def harden_accounts() -> None:
    """启动时：设置了 PHOTOHUB_ADMIN_PASSWORD 就建/重置管理员 admin。"""
    import os

    with get_conn() as conn:
        conn.execute("UPDATE users SET role = 'viewer' WHERE role NOT IN ('admin', 'viewer')")
        pwd = os.environ.get("PHOTOHUB_ADMIN_PASSWORD", "")
        if len(pwd) >= 6:
            row = conn.execute("SELECT id FROM users WHERE account = 'admin'").fetchone()
            if row:
                conn.execute(
                    "UPDATE users SET password_hash = ?, role = 'admin', status = '正常' WHERE id = ?",
                    (hash_password(pwd), row["id"]),
                )
            else:
                conn.execute(
                    "INSERT INTO users (account, name, password_hash, dept, role) VALUES ('admin', '管理员', ?, '', 'admin')",
                    (hash_password(pwd),),
                )
        conn.commit()



# ---------- 可编辑的角色权限 ----------
# 管理员永远拥有全部权限；只读成员的四项可由管理员勾选。账号管理只给管理员。
PERM_ITEMS = [
    ("export", "下载 PDF / 导出清单"),
    ("import", "导入 PDF / 样张"),
    ("edit", "编辑报告 / 样张参数"),
    ("delete", "删除报告 / 样张"),
]
_VIEWER_DEFAULT = {"export": 1, "import": 0, "edit": 0, "delete": 0}


def _ensure_perm_table(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS role_perms (role TEXT NOT NULL, perm TEXT NOT NULL, allowed INTEGER NOT NULL, PRIMARY KEY (role, perm))"
    )


def role_perms(role: str) -> dict[str, int]:
    if role == "admin":
        return {k: 1 for k, _ in PERM_ITEMS} | {"manage": 1}
    out = dict(_VIEWER_DEFAULT)
    with get_conn() as conn:
        _ensure_perm_table(conn)
        for r in conn.execute("SELECT perm, allowed FROM role_perms WHERE role = 'viewer'").fetchall():
            if r["perm"] in out:
                out[r["perm"]] = int(r["allowed"])
    return out | {"manage": 0}


def set_viewer_perms(perms: dict[str, Any]) -> dict[str, int]:
    with get_conn() as conn:
        _ensure_perm_table(conn)
        for k, _ in PERM_ITEMS:
            if k in perms:
                conn.execute(
                    "INSERT INTO role_perms (role, perm, allowed) VALUES ('viewer', ?, ?) "
                    "ON CONFLICT(role, perm) DO UPDATE SET allowed = excluded.allowed",
                    (k, 1 if perms[k] else 0),
                )
        conn.commit()
    return role_perms("viewer")
