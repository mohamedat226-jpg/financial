"""Authentication, role permissions and client-level access."""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone

from fastapi import Depends, Header

from . import config, db
from .errors import AppError, not_found

ROLES = ("admin", "manager", "accountant", "sales")
# permission -> (roles that hold it by default, English label, Arabic label)
PERMISSIONS = {
    "view_all_clients": (("manager",), "View all clients", "عرض جميع العملاء"),
    "edit_client": (("manager", "accountant", "sales"), "Register and edit clients", "تسجيل العملاء وتعديلهم"),
    "delete_client": ((), "Delete clients", "حذف العملاء"),
    "send_questionnaire": (("manager", "accountant", "sales"), "Send questionnaires", "إرسال الاستبيانات"),
    "edit_kyc": (("manager", "accountant"), "Complete the questionnaire", "تعبئة استبيان العميل"),
    "upload_documents": (("manager", "accountant"), "Upload documents", "رفع المستندات"),
    "waive_documents": (("manager",), "Waive a required document", "الاستثناء من مستند مطلوب"),
    "assess": (("manager", "accountant"), "Generate assessments", "إعداد التقييم الأولي"),
    "review_assessment": (("manager",), "Review assessments and edit workload", "مراجعة التقييم وتعديل حجم العمل"),
    "view_pricing": (("manager",), "View pricing, cost and margin", "عرض التسعير والتكلفة والهامش"),
    "create_quote": (("manager",), "Review pricing and prepare quotes", "مراجعة التسعير وإعداد عروض الأسعار"),
    "view_quotes": (("manager", "sales"), "View and track quotes", "عرض عروض الأسعار ومتابعتها"),
    "track_quotes": (("manager", "sales"), "Record quote sent / accepted / rejected", "تسجيل إرسال العرض وقبوله ورفضه"),
    "approve_quote": ((), "Give final approval to quotes", "الاعتماد النهائي لعروض الأسعار"),
    "manage_pricing": ((), "Manage pricing configuration", "إدارة إعدادات التسعير"),
    "manage_users": ((), "Manage users and permissions", "إدارة المستخدمين والصلاحيات"),
    "view_audit": ((), "View the audit trail", "عرض سجل التدقيق"),
}
SYSTEM_ADMIN = "System Administrator"      # name given to the first user; shown in the reader's language
_fails: dict[str, list[float]] = {}
_fail_lock = threading.Lock()


def _sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600_000)
    return f"pbkdf2${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    _, salt, digest = stored.split("$")
    return hmac.compare_digest(hash_password(password, bytes.fromhex(salt)).split("$")[2], digest)


def check_password(password: str) -> None:
    if len(password) < 8:
        raise AppError(400, "Password must be at least 8 characters", "يجب ألا تقل كلمة المرور عن 8 أحرف")


def create_user(username: str, full_name: str, password: str, role: str, by: str) -> int:
    username = username.strip().lower()
    if role not in ROLES:
        raise AppError(400, "Invalid role", "الدور غير صحيح")
    check_password(password)
    with db.tx() as c:
        if db.q1("SELECT 1 FROM users WHERE username=?", (username,)):
            raise AppError(409, "Username already exists", "اسم المستخدم مستخدم من قبل")
        uid = c.execute("INSERT INTO users(username,full_name,password_hash,role,created_at) VALUES (?,?,?,?,?)",
                        (username, full_name.strip(), hash_password(password), role, db.now())).lastrowid
        db.log(by, "user", uid, "create", new={"username": username, "role": role})
        return uid


def ensure_bootstrap_admin() -> str | None:
    if db.q1("SELECT 1 FROM users LIMIT 1"):
        return None
    given = os.environ.get("PRICING_ADMIN_PASSWORD")
    pwd = given or secrets.token_urlsafe(12)
    create_user("admin", SYSTEM_ADMIN, pwd, "admin", "system")
    return None if given else pwd


def login(username: str, password: str) -> str:
    username = username.strip().lower()
    with _fail_lock:
        recent = [t for t in _fails.get(username, []) if t > time.time() - 300]
        if recent:
            _fails[username] = recent
        else:
            _fails.pop(username, None)
    if len(recent) >= 8:
        raise AppError(429, "Too many failed attempts. Try again in 5 minutes.", "محاولات كثيرة غير ناجحة. حاول بعد 5 دقائق.")
    u = db.q1("SELECT * FROM users WHERE username=? AND active=1", (username,))
    if not u or not verify_password(password, u["password_hash"]):
        with _fail_lock:
            if len(_fails) > 5000:
                _fails.clear()
            _fails.setdefault(username, []).append(time.time())
        raise AppError(401, "Invalid username or password", "اسم المستخدم أو كلمة المرور غير صحيحة")
    with _fail_lock:
        _fails.pop(username, None)
    return open_session(u)


def open_session(u: dict) -> str:
    token = secrets.token_urlsafe(32)
    exp = (datetime.now(timezone.utc) + timedelta(hours=config.SESSION_HOURS)).isoformat()
    with db.tx() as c:
        c.execute("DELETE FROM sessions WHERE expires_at<?", (datetime.now(timezone.utc).isoformat(),))
        c.execute("INSERT INTO sessions VALUES (?,?,?)", (_sha(token), u["id"], exp))
        db.log(u["username"], "user", u["id"], "login")
    return token


def logout(token_hash: str) -> None:
    with db.tx() as c:
        c.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))


def role_permissions(role: str) -> set[str]:
    if role == "admin":
        return set(PERMISSIONS)
    return {r["permission"] for r in db.q("SELECT permission FROM user_permissions WHERE role=? AND allowed=1", (role,))}


def current_user(authorization: str | None = Header(default=None)) -> dict:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AppError(401, "Not signed in", "لم يتم تسجيل الدخول")
    th = _sha(authorization.split(" ", 1)[1].strip())
    u = db.q1("SELECT u.id,u.username,u.full_name,u.role,u.active,s.expires_at FROM sessions s JOIN users u ON u.id=s.user_id "
              "WHERE s.token_hash=?", (th,))
    if not u or not u["active"] or u["expires_at"] < datetime.now(timezone.utc).isoformat():
        raise AppError(401, "Session expired", "انتهت الجلسة")
    return {**u, "token_hash": th, "perms": role_permissions(u["role"])}


def forbidden() -> AppError:
    return AppError(403, "You do not have permission for this action", "ليست لديك صلاحية لهذا الإجراء")


def require(*perms: str):
    """Dependency: the user must hold every listed permission."""
    def dep(user: dict = Depends(current_user)) -> dict:
        if not set(perms) <= user["perms"]:
            raise forbidden()
        return user
    return dep


def visible_sql(user: dict, alias: str = "c") -> tuple[str, list]:
    """SQL condition limiting clients to those the user may see (deleted clients are never visible)."""
    base = f"{alias}.deleted_at IS NULL"
    if "view_all_clients" in user["perms"]:
        return base, []
    return f"{base} AND ({alias}.created_by=? OR {alias}.assigned_to=?)", [user["id"], user["id"]]


def client_for(user: dict, cid: int) -> dict:
    """Client row, or 404 when it does not exist or is outside the user's scope (existence is not revealed)."""
    cond, args = visible_sql(user)
    c = db.q1(f"SELECT c.* FROM clients c WHERE c.id=? AND {cond}", [cid, *args])
    if not c:
        raise not_found()
    return c
