"""Kết nối tài khoản mạng xã hội bằng OAuth (Authorization Code) và lấy / làm mới token.

- `state` cho mọi nền tảng (chống CSRF), dùng một lần, hết hạn sau 10 phút; PKCE cho Google
  (S256 base64url) và TikTok (SHA-256 dạng hex, theo Login Kit Desktop).
- Facebook / Instagram (cùng ứng dụng Meta): đổi mã → token ngắn hạn → token dài hạn (~60 ngày)
  → danh sách Trang; chủ dự án chọn Trang / tài khoản Instagram rồi mới lưu.
- Token chỉ nằm trong SecretsStore (`token:<id>`); không bao giờ vào URL được ghi nhật ký,
  sự kiện hay thông báo lỗi."""
from __future__ import annotations

import base64
import hashlib
import secrets as _rand
import threading
from urllib.parse import urlencode

from .. import notify
from ..secrets_store import SecretsStore
from ..store import Store
from ..util import now as _util_now
from . import accounts as _acc
from .http import PlatformError, request_json
from .platforms import PLATFORMS

PLATFORM_NAMES = ("youtube", "tiktok", "facebook", "instagram")
NAMES = {"youtube": "YouTube", "tiktok": "TikTok", "facebook": "Facebook",
         "instagram": "Instagram"}
APP_KEY = {"youtube": "youtube", "tiktok": "tiktok", "facebook": "meta", "instagram": "meta"}
APP_NAMES = {"youtube": "YouTube (Google)", "tiktok": "TikTok", "meta": "Meta (Facebook/Instagram)"}

PENDING_TTL = 600            # state / lựa chọn Trang sống 10 phút
REFRESH_MARGIN = 300         # làm mới khi còn < 5 phút
META_WARN = 7 * 86400        # cảnh báo token Meta khi còn < 7 ngày
META_DEFAULT_LIFETIME = 60 * 86400
RELOGIN = "Tài khoản cần đăng nhập lại"
BAD_STATE = ("Phiên đăng nhập không hợp lệ hoặc đã hết hạn. Chưa lưu gì — "
             "quay lại trang Tài khoản và bấm Thêm tài khoản để thử lại.")
PENDING_PREFIX = "oauth_pending:"
CHOOSE_PREFIX = "oauth_choose:"


def _key(prefix: str, secret: str) -> str:
    """Khóa lưu = SHA-256 của giá trị bí mật: giá trị kẻ tấn công gửi lên không bao giờ được
    so sánh trực tiếp (tra dict theo hash), và tệp bí mật không chứa state / pending_id thô."""
    return prefix + hashlib.sha256(secret.encode("utf-8")).hexdigest()


def _now() -> float:
    return _util_now()


class OAuthError(Exception):
    """Lỗi do người dùng / phiên (hiện trang lỗi 400 tiếng Việt, không lưu gì)."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def redirect_uri(port: int, platform: str) -> str:
    # Meta chỉ cho phép http ở địa chỉ "localhost" (chế độ Development); Google/TikTok dùng 127.0.0.1
    host = "localhost" if platform in ("facebook", "instagram") else "127.0.0.1"
    return f"http://{host}:{port}/oauth/{platform}/callback"


def pkce_challenge(verifier: str, kind: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii"))
    if kind == "hex":  # TikTok Login Kit Desktop
        return digest.hexdigest()
    return base64.urlsafe_b64encode(digest.digest()).rstrip(b"=").decode("ascii")  # RFC 7636


def _check_platform(platform: str) -> dict:
    if platform not in PLATFORM_NAMES:
        raise OAuthError(f"Nền tảng không hợp lệ: {platform}", 404)
    return PLATFORMS[platform]


def _app(platform: str, secrets: SecretsStore) -> tuple[str, str]:
    key = APP_KEY[platform]
    cred = secrets.get(f"app:{key}") or {}
    cid, csec = cred.get("client_id"), cred.get("client_secret")
    if not cid or not csec:
        raise OAuthError(f"Chưa nhập mã ứng dụng {APP_NAMES[key]}. Vào trang Tài khoản, nhập "
                         "Client ID / Client Secret rồi bấm Thêm tài khoản lại.")
    return cid, csec


def _purge_expired(secrets: SecretsStore) -> None:
    t = _now()
    for k in secrets.keys():
        if k.startswith((PENDING_PREFIX, CHOOSE_PREFIX)):
            v = secrets.get(k)
            if v is None or float(v.get("expires_at") or 0) < t:
                secrets.delete(k)


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ------------------------------------------------------------------ bắt đầu
def start(platform: str, redirect_uri: str, store: Store, secrets: SecretsStore) -> str:
    """Trả URL trang đăng nhập của nền tảng; lưu `state` (+ PKCE verifier) 10 phút."""
    p = _check_platform(platform)
    cid, _ = _app(platform, secrets)
    _purge_expired(secrets)
    state = _rand.token_urlsafe(32)
    pending = {"platform": platform, "redirect_uri": redirect_uri,
               "expires_at": _now() + PENDING_TTL}
    params = {"client_key" if platform == "tiktok" else "client_id": cid,
              "redirect_uri": redirect_uri, "response_type": "code",
              "scope": p["scope_sep"].join(p["scopes"]), "state": state}
    if p["pkce"]:
        verifier = _rand.token_urlsafe(64)  # 86 ký tự [A-Za-z0-9-_], trong khoảng 43..128
        pending["verifier"] = verifier
        params.update(code_challenge=pkce_challenge(verifier, p["pkce"]),
                      code_challenge_method="S256")
    if platform == "youtube":
        params.update(access_type="offline", prompt="consent")
    secrets.set(_key(PENDING_PREFIX, state), pending)
    return f"{p['auth_url']}?{urlencode(params)}"


# ------------------------------------------------------------------ callback
def finish(platform: str, query: dict, redirect_uri: str, store: Store,
           secrets: SecretsStore) -> dict:
    """Xử lý callback. Trả `{"accounts": [...]}` hoặc (Meta) `{"choose": [...], "pending_id"}`.
    `state` thiếu / sai / hết hạn / đã dùng, hoặc nền tảng báo `error` → OAuthError 400,
    không lưu gì."""
    _check_platform(platform)
    state = query.get("state") or ""
    pending = secrets.pop(_key(PENDING_PREFIX, state)) if 0 < len(state) <= 200 else None
    if (pending is None or pending.get("platform") != platform
            or pending.get("redirect_uri") != redirect_uri
            or float(pending.get("expires_at") or 0) < _now()):
        # kể cả khi có `error`: không hiện chữ từ URL khi state không hợp lệ (trang bất kỳ có thể
        # mở /oauth/<p>/callback?error=…&error_description=<chữ của kẻ tấn công>)
        raise OAuthError(BAD_STATE)
    if query.get("error"):
        desc = str(query.get("error_description") or query.get("error_reason")
                   or query["error"])[:200]
        raise OAuthError(f"{NAMES[platform]} báo lỗi: {desc}. Chưa lưu gì — bấm Thêm tài khoản "
                         "để thử lại.")
    code = query.get("code")
    if not code:
        raise OAuthError(f"{NAMES[platform]} không gửi mã đăng nhập. Chưa lưu gì — "
                         "bấm Thêm tài khoản để thử lại.")
    if platform == "youtube":
        return _finish_youtube(code, pending, store, secrets)
    if platform == "tiktok":
        return _finish_tiktok(code, pending, store, secrets)
    return _finish_meta(platform, code, pending, secrets)


def _account_dict(a: _acc.Account) -> dict:
    return {"id": a.id, "platform": a.platform, "name": a.name}


def _save_account(store: Store, secrets: SecretsStore, platform: str, remote_id: str,
                  name: str, expires_at: float | None, token: dict) -> dict:
    existed = _acc.find_account(store, platform, remote_id) is not None
    a = _acc.upsert_account(store, platform, remote_id, name, expires_at)
    try:
        secrets.set(_acc.token_key(a.id), token)
    except BaseException:
        if not existed:
            _acc.delete_account(store, a.id)
        raise
    notify.log(store, "account", f"Đã kết nối {NAMES[platform]}: {name}")
    return _account_dict(a)


def _exchange_code(platform: str, code: str, pending: dict, secrets: SecretsStore) -> dict:
    cid, csec = _app(platform, secrets)
    form = {"client_key" if platform == "tiktok" else "client_id": cid, "client_secret": csec,
            "code": code, "grant_type": "authorization_code",
            "redirect_uri": pending["redirect_uri"]}
    if pending.get("verifier"):
        form["code_verifier"] = pending["verifier"]
    tok = request_json("POST", PLATFORMS[platform]["token_url"], form=form)
    if not tok.get("access_token"):
        raise PlatformError(_oauth_error_text(tok, platform), True, None)
    return tok


def _oauth_error_text(tok: dict, platform: str) -> str:
    # TikTok có thể trả lỗi kèm HTTP 200: {"error": "...", "error_description": "..."}
    err = tok.get("error")
    if isinstance(err, dict):
        err = err.get("message") or err.get("code")
    desc = tok.get("error_description")
    text = ": ".join(str(x) for x in (err, desc) if x) or "không nhận được mã truy cập"
    return f"{NAMES[platform]}: {text[:300]}"


def _finish_youtube(code, pending, store, secrets) -> dict:
    tok = _exchange_code("youtube", code, pending, secrets)
    if not tok.get("refresh_token"):
        raise OAuthError("Google không trả mã làm mới (refresh token). Vào "
                         "myaccount.google.com/permissions gỡ quyền của ứng dụng rồi kết nối lại.")
    t = _now()
    data = request_json("GET", f"{PLATFORMS['youtube']['api_base']}/channels",
                        params={"part": "snippet", "mine": "true"},
                        headers=_bearer(tok["access_token"]))
    items = [i for i in data.get("items") or [] if isinstance(i, dict) and i.get("id")]
    if not items:
        raise OAuthError("Tài khoản Google này chưa có kênh YouTube. Tạo kênh rồi kết nối lại.")
    blob = {"access_token": tok["access_token"], "refresh_token": tok["refresh_token"],
            "expires_at": t + float(tok.get("expires_in") or 3600)}
    out = [_save_account(store, secrets, "youtube", str(i["id"]),
                         str((i.get("snippet") or {}).get("title") or i["id"]), None, blob)
           for i in items]
    return {"accounts": out}


def _finish_tiktok(code, pending, store, secrets) -> dict:
    tok = _exchange_code("tiktok", code, pending, secrets)
    t = _now()
    data = request_json("GET", f"{PLATFORMS['tiktok']['api_base']}/user/info/",
                        params={"fields": "open_id,display_name"},
                        headers=_bearer(tok["access_token"]))
    _tiktok_check(data)
    user = (data.get("data") or {}).get("user") or {}
    open_id = str(user.get("open_id") or tok.get("open_id") or "")
    if not open_id:
        raise PlatformError("TikTok không trả mã người dùng (open_id)", True, None)
    refresh_at = t + float(tok.get("refresh_expires_in") or 180 * 86400)
    blob = {"access_token": tok["access_token"], "refresh_token": tok.get("refresh_token", ""),
            "expires_at": t + float(tok.get("expires_in") or 86400),
            "refresh_expires_at": refresh_at, "open_id": open_id}
    name = str(user.get("display_name") or open_id)
    return {"accounts": [_save_account(store, secrets, "tiktok", open_id, name, refresh_at, blob)]}


def _tiktok_check(data: dict) -> None:
    err = data.get("error")
    if isinstance(err, dict) and err.get("code") not in (None, "ok"):
        raise PlatformError(f"TikTok: {err.get('message') or err.get('code')}"[:300], True, None)


def _finish_meta(platform, code, pending, secrets) -> dict:
    p = PLATFORMS[platform]
    cid, csec = _app(platform, secrets)
    short = _exchange_code(platform, code, pending, secrets)
    t = _now()
    long = request_json("POST", p["token_url"], form={
        "grant_type": "fb_exchange_token", "client_id": cid, "client_secret": csec,
        "fb_exchange_token": short["access_token"]})
    user_token = long.get("access_token")
    if not user_token:
        raise PlatformError(_oauth_error_text(long, platform), True, None)
    user_exp = t + float(long.get("expires_in") or META_DEFAULT_LIFETIME)
    data = request_json("GET", f"{p['api_base']}/me/accounts",
                        params={"fields": "id,name,access_token,"
                                          "instagram_business_account{id,username}",
                                "limit": "100"},
                        headers=_bearer(user_token))
    items = []
    for page in data.get("data") or []:
        if not isinstance(page, dict) or not page.get("id") or not page.get("access_token"):
            continue
        if platform == "facebook":
            items.append({"remote_id": str(page["id"]), "name": str(page.get("name") or page["id"]),
                          "page_id": str(page["id"]), "page_access_token": page["access_token"]})
        else:
            ig = page.get("instagram_business_account") or {}
            if ig.get("id"):
                items.append({"remote_id": str(ig["id"]),
                              "name": f"@{ig['username']}" if ig.get("username") else str(ig["id"]),
                              "page_id": str(page["id"]), "page_access_token": page["access_token"]})
    if not items:
        if platform == "facebook":
            raise OAuthError("Tài khoản Facebook này không quản trị Trang nào (hoặc chưa cấp quyền "
                             "cho Trang khi đăng nhập). Chưa lưu gì.")
        raise OAuthError("Không thấy tài khoản Instagram doanh nghiệp / nhà sáng tạo nào liên kết "
                         "với Trang của bạn. Liên kết Instagram với Trang rồi thử lại. Chưa lưu gì.")
    pending_id = _rand.token_urlsafe(24)
    secrets.set(_key(CHOOSE_PREFIX, pending_id), {
        "platform": platform, "expires_at": _now() + PENDING_TTL, "user_token": user_token,
        "user_expires_at": user_exp, "items": items})
    return {"choose": [{"remote_id": i["remote_id"], "name": i["name"]} for i in items],
            "pending_id": pending_id}


def choose(pending_id: str, remote_ids: list[str], store: Store, secrets: SecretsStore) -> dict:
    """Lưu các Trang / tài khoản Instagram chủ dự án đã chọn (dùng một lần)."""
    key = _key(CHOOSE_PREFIX, pending_id or "")
    pend = secrets.get(key) if 0 < len(pending_id or "") <= 200 else None
    if pend is None or float(pend.get("expires_at") or 0) < _now():
        raise OAuthError("Phiên chọn Trang đã hết hạn hoặc đã dùng. Bấm Thêm tài khoản để thử lại.")
    wanted = set(remote_ids or [])
    chosen = [i for i in pend.get("items") or [] if i.get("remote_id") in wanted]
    if not chosen:
        raise OAuthError("Chưa chọn mục nào. Quay lại, đánh dấu ít nhất một mục rồi bấm Lưu.")
    if secrets.pop(key) is None:  # bấm Lưu hai lần cùng lúc
        raise OAuthError("Phiên chọn Trang đã hết hạn hoặc đã dùng. Bấm Thêm tài khoản để thử lại.")
    platform = pend["platform"]
    user_token, user_exp = pend["user_token"], float(pend["user_expires_at"])
    out = []
    for i in chosen:
        if platform == "facebook":
            # mã Trang lấy bằng mã người dùng dài hạn không có hạn → không cảnh báo 60 ngày
            blob = {"access_token": i["page_access_token"], "user_access_token": user_token,
                    "page_id": i["page_id"], "expires_at": None}
            exp = None
        else:  # Instagram đăng bằng mã người dùng dài hạn (~60 ngày)
            blob = {"access_token": user_token, "page_id": i["page_id"],
                    "page_access_token": i["page_access_token"], "expires_at": user_exp}
            exp = user_exp
        out.append(_save_account(store, secrets, platform, i["remote_id"], i["name"], exp,
                                 blob))
    return {"accounts": out}


# ------------------------------------------------------------------ token khi đăng bài
_REFRESH_LOCKS: dict[tuple[str, int], threading.Lock] = {}
_GUARD = threading.Lock()


def _refresh_lock(secrets: SecretsStore, account_id: int) -> threading.Lock:
    with _GUARD:
        return _REFRESH_LOCKS.setdefault((str(secrets.path), account_id), threading.Lock())


def _relogin(store: Store, account: _acc.Account) -> PlatformError:
    """Đánh dấu cần đăng nhập lại; chỉ báo (toast) lần đầu chuyển trạng thái."""
    with _GUARD:
        cur = _acc.get_account(store, account.id)
        first = cur is not None and cur.status != "can_dang_nhap_lai"
        if first:
            _acc.set_status(store, account.id, "can_dang_nhap_lai")
    if first:
        notify.log(store, "error",
                   f"Tài khoản {NAMES.get(account.platform, account.platform)} \"{account.name}\" "
                   "cần đăng nhập lại — vào trang Tài khoản, bấm Thêm tài khoản.", toast=True)
    return PlatformError(RELOGIN, False, None)


def access_token(account_id: int, store: Store, secrets: SecretsStore) -> str:
    a = _acc.get_account(store, account_id)
    if a is None:
        raise PlatformError(f"Không tìm thấy tài khoản #{account_id}", True, None)
    if a.status == "can_dang_nhap_lai":
        raise PlatformError(RELOGIN, False, None)
    tok = secrets.get(_acc.token_key(a.id))
    if not tok or not tok.get("access_token"):
        raise _relogin(store, a)
    if a.platform in ("facebook", "instagram"):
        return _meta_token(store, secrets, a, tok)
    if float(tok.get("expires_at") or 0) - _now() >= REFRESH_MARGIN:
        return tok["access_token"]
    with _refresh_lock(secrets, a.id):
        tok = secrets.get(_acc.token_key(a.id)) or {}
        if tok.get("access_token") and float(tok.get("expires_at") or 0) - _now() >= REFRESH_MARGIN:
            return tok["access_token"]  # luồng khác vừa làm mới xong
        return _refresh(store, secrets, a, tok)


def _refresh(store: Store, secrets: SecretsStore, a: _acc.Account, tok: dict) -> str:
    if not tok.get("refresh_token"):
        raise _relogin(store, a)
    try:
        cid, csec = _app(a.platform, secrets)
    except OAuthError:
        raise _relogin(store, a) from None
    p = PLATFORMS[a.platform]
    form = {"client_key" if a.platform == "tiktok" else "client_id": cid, "client_secret": csec,
            "grant_type": "refresh_token", "refresh_token": tok["refresh_token"]}
    try:
        new = request_json("POST", p["token_url"], form=form)
    except PlatformError as exc:
        if exc.permanent:  # vd. invalid_grant: refresh token bị thu hồi / hết hạn
            raise _relogin(store, a) from None
        raise PlatformError(f"Chưa làm mới được mã đăng nhập: {exc.message}", False,
                            exc.status) from None
    if not new.get("access_token"):
        raise _relogin(store, a)
    t = _now()
    tok = dict(tok, access_token=new["access_token"],
               expires_at=t + float(new.get("expires_in") or 3600))
    if new.get("refresh_token"):  # TikTok xoay vòng; Google giữ cái cũ
        tok["refresh_token"] = new["refresh_token"]
    if new.get("refresh_expires_in"):
        tok["refresh_expires_at"] = t + float(new["refresh_expires_in"])
        _acc.set_token_expires_at(store, a.id, tok["refresh_expires_at"])
    secrets.set(_acc.token_key(a.id), tok)
    return tok["access_token"]


def _meta_token(store: Store, secrets: SecretsStore, a: _acc.Account, tok: dict) -> str:
    if a.platform == "facebook":  # mã Trang không hết hạn (kể cả tài khoản lưu kèm hạn cũ)
        return tok["access_token"]
    exp = tok.get("expires_at") or a.token_expires_at
    if exp is not None:
        left = float(exp) - _now()
        if left <= 0:
            raise _relogin(store, a)
        if left < META_WARN:
            _warn_once(store, secrets, a, left)
    return tok["access_token"]


def _warn_once(store: Store, secrets: SecretsStore, a: _acc.Account, left: float) -> None:
    key = _acc.token_key(a.id)
    with _GUARD:
        tok = secrets.get(key)
        if not tok or tok.get("warned"):
            return
        tok["warned"] = True
        secrets.set(key, tok)
    days = max(0, int(left // 86400))
    notify.log(store, "account",
               f"Tài khoản {NAMES[a.platform]} \"{a.name}\" cần đăng nhập lại trong {days} ngày "
               "nữa (mã đăng nhập Meta sắp hết hạn) — vào trang Tài khoản, bấm Thêm tài khoản.",
               toast=True)


def check_expiry(store: Store, secrets: SecretsStore) -> None:
    """Gọi định kỳ (vòng phục vụ): cảnh báo token Instagram (Meta, ~60 ngày) sắp hết hạn,
    đánh dấu cái đã hết hạn. Trang Facebook dùng mã Trang không hết hạn."""
    for a in _acc.list_accounts(store):
        if a.platform != "instagram" or a.status != "ok":
            continue
        tok = secrets.get(_acc.token_key(a.id))
        if not tok or not tok.get("access_token"):
            continue
        try:
            _meta_token(store, secrets, a, tok)
        except PlatformError:
            pass
