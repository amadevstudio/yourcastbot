# -*- coding: utf-8 -*-
"""Localhost admin API + SPA. Nginx proxies /api and /app here."""
from __future__ import annotations

import os
import shutil
import tempfile
import time
from contextlib import ExitStack
from typing import Literal, Optional
from urllib.parse import urlparse

from fastapi import (
    APIRouter, Depends, FastAPI, File, Form, HTTPException, Request, Response,
    UploadFile)
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from starlette.middleware.base import BaseHTTPMiddleware

import config
from app.admin_web import auth, diag, economics, mail_jobs, mail_variants, plan_table, product, queries, webhooks
from app.service.plan import channels as channel_plan, features as plan_features, rates as ai_rates
from db import plan_grants
from lib.tools.logger import logger, redact
from lib.tools.money import MAX_CENTS

ADMIN_HOST = "127.0.0.1"
ADMIN_PORT = int(os.environ.get("YOURCAST_ADMIN_PORT") or "8765")
DIST_DIR = os.path.join(config.BASE_DIR, "admin", "web", "dist")
COOKIE_KW = {
    "httponly": True,
    "secure": bool(getattr(config, "server", False)),
    "samesite": "lax",
    "path": "/",
    "max_age": auth.SESSION_TTL_SEC,
}

app = FastAPI(title="Yourcast admin", docs_url=None, redoc_url=None)
api = APIRouter(prefix="/api")


class LoginBody(BaseModel):
    mail: str
    password: str


class MailResolution(BaseModel):
    token: str
    decision: Literal["sent", "failed", "retry"]


class TariffBody(BaseModel):
    id: int
    level: int
    price: int = Field(ge=1, le=MAX_CENTS)  # cents; 0 would renew the plan from an empty balance
    notify_count: int = Field(ge=-1, le=100_000)  # -1: no limit
    compression: int = Field(0, ge=0, le=1)
    channel_control: int = Field(0, ge=0, le=1)


class PlanProfileBody(BaseModel):
    name: str  # features.NONE, TRIAL, level:<n>, grant:<kind>
    features: dict  # {feature: value}; {} resets the profile to config's


class RatesBody(BaseModel):
    rates: dict  # {rate: USD}, app/service/plan/rates.py; {} resets them to config's


MAX_PLAN_CHANNELS = 20  # each one is a Bot API lookup on save and a getChatMember per holder an hour


class ChannelPlanBody(BaseModel):
    enabled: bool  # on only with a channel listed
    channels: list[str] = Field(max_length=MAX_PLAN_CHANNELS)  # @name, t.me/name or the -100 id, as typed


# The SPA's own files only (admin/web: no inline script, no other origin); React sets styles through
# the CSSOM, and blob: is the mail form's previews of the images picked.
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; "
       "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


class _NoCacheHTML(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        if getattr(config, "server", False):
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        if path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")  # users, payments: never in a cache
        if path.startswith("/app"):
            response.headers.setdefault("X-Frame-Options", "DENY")
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault(
                "Referrer-Policy", "same-origin")
            response.headers.setdefault("Content-Security-Policy", CSP)
            if not path.startswith("/app/assets/"):  # hashed names: those may be cached
                response.headers.setdefault("Cache-Control", "no-store")
        return response


def _origin(url: str) -> tuple:
    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    try:
        port = parsed.port or {"https": 443, "http": 80}.get(scheme)
    except ValueError:
        return ()
    return scheme, (parsed.hostname or "").lower(), port


def _csrf_ok(request: Request) -> bool:
    """A state-changing /api request comes from the admin's own page: its Origin (else Referer)
    is this site's, scheme, host and port alike (the scheme nginx says, X-Forwarded-Proto: it ends
    TLS). A request with neither is believed only when it did not come through nginx (a script on
    the server, the tests): a browser sends Origin with every POST."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return True
    host = request.headers.get("host") or ""
    peer = request.client.host if request.client else ""
    forwarded = request.headers.get("x-forwarded-proto", "").strip().lower()
    scheme = forwarded if forwarded and peer in TRUSTED_PROXIES else request.url.scheme
    own = _origin("%s://%s" % (scheme, host))
    origin = request.headers.get("origin") or request.headers.get("referer")
    if origin:
        return bool(own) and _origin(origin) == own
    return "x-real-ip" not in request.headers and own[1] in {"testserver", "127.0.0.1", "localhost"}


class _Csrf(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.url.path.startswith("/api/") and not _csrf_ok(request):
            return JSONResponse({"detail": "bad origin"}, status_code=403)
        return await call_next(request)


app.add_middleware(_Csrf)
app.add_middleware(_NoCacheHTML)


# nginx (deploy/nginx-yourcast-*.conf) sets X-Real-IP to the client's address; only a request
# from it is believed. X-Forwarded-For is not: its first address is whatever the client sent.
TRUSTED_PROXIES = {"127.0.0.1", "::1"}
MAX_ACCOUNT_ATTEMPTS = 30  # failures per mail in the window, from any address (higher than one address's:
# a guess spread over many addresses stops, the owner is not locked out by 8 wrong tries of a stranger)


def _client_ip(request: Request) -> str:
    peer = request.client.host if request.client else "unknown"
    real = request.headers.get("x-real-ip", "").strip()
    return real if real and peer in TRUSTED_PROXIES else peer


def current_admin(request: Request, response: Response) -> dict:
    payload = auth.read_session(request.cookies.get(auth.COOKIE_NAME))
    if not payload or not queries.admin_exists(payload["id"]):
        raise HTTPException(status_code=401, detail="auth required")
    if auth.needs_refresh(payload):
        response.set_cookie(auth.COOKIE_NAME, auth.sign_session(payload["id"], payload["mail"]), **COOKIE_KW)
    return payload


def diag_access(request: Request) -> None:
    """Read-only reports by a separate token, never the admin session.

    The token (constants.diagToken) opens only GET /api/diag/*: no tariffs,
    no mailings. Unset: 404. Wrong tokens share the login rate limit.
    """
    configured = getattr(config, "diag_token", None)
    if not diag.enabled(configured):
        raise HTTPException(status_code=404, detail="not found")
    ip = _client_ip(request)
    key = "diag:" + ip
    if not auth.login_allowed(key):
        raise HTTPException(status_code=429, detail="too many attempts")
    if not diag.token_ok(request.headers.get("authorization"), configured):
        auth.register_login_failure(key)
        raise HTTPException(status_code=401, detail="bad token")
    logger.log("admin diag", request.url.path, "ip", ip)


def _diag_text(run, *args, **kwargs) -> PlainTextResponse:
    conn = diag.connect_ro()
    try:
        return PlainTextResponse(diag.as_text(run, conn, *args, **kwargs))
    finally:
        conn.close()


@api.get("/health")
def health():
    return {"ok": True}


@api.get("/diag/ping")
def diag_ping(_access: None = Depends(diag_access)):
    return PlainTextResponse("ok\n")


@api.get("/diag/audit")
def diag_audit(_access: None = Depends(diag_access)):
    return _diag_text(diag.audit)


@api.get("/diag/refetches")
def diag_refetches(hours: int = 24, _access: None = Depends(diag_access)):
    if not 1 <= hours <= 72:
        raise HTTPException(status_code=400, detail="hours: 1..72")
    return _diag_text(diag.refetches, hours=hours)


@api.get("/diag/digest")
def diag_digest(hours: int = 6, _access: None = Depends(diag_access)):
    if not 1 <= hours <= 168:
        raise HTTPException(status_code=400, detail="hours: 1..168")
    return _diag_text(diag.digest_stats, hours=hours)


@api.get("/diag/outbox")
def diag_outbox(hours: int = 6, _access: None = Depends(diag_access)):
    if not 1 <= hours <= 168:
        raise HTTPException(status_code=400, detail="hours: 1..168")
    return _diag_text(diag.outbox_stats, hours=hours)


@api.get("/diag/errors")
def diag_errors(hours: int = 24, q: Optional[str] = None, _access: None = Depends(diag_access)):
    if not 1 <= hours <= 72:
        raise HTTPException(status_code=400, detail="hours: 1..72")
    if q is not None and len(q.strip()) < 4:
        raise HTTPException(status_code=400, detail="q: at least 4 characters")
    return _diag_text(diag.errors, hours=hours, q=q.strip() if q else None)


@api.get("/diag/feed")
def diag_feed(channel: int, _access: None = Depends(diag_access)):
    return _diag_text(diag.feed_probe, channel)


@api.get("/diag/missed")
def diag_missed(
        tg: int, hour: Optional[str] = None,
        _access: None = Depends(diag_access)):
    try:
        start = diag.parse_hour(hour) if hour else None
    except ValueError:
        raise HTTPException(status_code=400, detail="hour: YYYY-MM-DD HH")
    return _diag_text(diag.report, tg, hour=start)


@api.post("/login")
def login(body: LoginBody, request: Request, response: Response):
    ip = _client_ip(request)
    account = "mail:" + body.mail.strip().lower()
    if not auth.login_allowed(ip) or not auth.login_allowed(account, limit=MAX_ACCOUNT_ATTEMPTS):
        raise HTTPException(status_code=429, detail="Слишком много попыток")
    admin = queries.find_admin(body.mail.strip(), body.password)
    if not admin:
        auth.register_login_failure(ip)
        auth.register_login_failure(account)
        raise HTTPException(status_code=401, detail="Неверная почта или пароль")
    auth.clear_login_failures(ip)
    response.set_cookie(
        auth.COOKIE_NAME, auth.sign_session(admin["id"], admin["mail"]),
        **COOKIE_KW)
    return {"ok": True, "mail": admin["mail"]}


@api.post("/logout")
def logout(response: Response, admin: dict = Depends(current_admin)):
    auth.revoke_sessions(admin["id"])  # every cookie of this admin ends, not only this browser's
    response.delete_cookie(auth.COOKIE_NAME, path="/")
    return {"ok": True}


@api.get("/me")
def me(admin: dict = Depends(current_admin)):
    return {"id": admin["id"], "mail": admin["mail"]}


@api.get("/stats")
def stats(_admin: dict = Depends(current_admin)):
    return queries.stats()


@api.get("/users")
def users(
        page: int = 1,
        tgid: Optional[str] = None,
        _admin: dict = Depends(current_admin)):
    return queries.list_users(page=page, tgid=tgid)


@api.get("/economics")
def economics_report(days: int = 30, _admin: dict = Depends(current_admin)):
    return economics.economics(days=days)


@api.get("/product")
def product_report(days: int = 30, _admin: dict = Depends(current_admin)):
    return product.product(days=days)


@api.get("/tariffs")
def tariffs(_admin: dict = Depends(current_admin)):
    return {"tariffs": queries.list_tariffs()}


@api.post("/tariffs")
def save_tariff(body: TariffBody, _admin: dict = Depends(current_admin)):
    row = queries.update_tariff(
        body.id, body.level, body.price, body.notify_count,
        body.compression, body.channel_control)
    if row is None:
        raise HTTPException(status_code=404, detail="tariff not found")
    return row


def _plan_profiles() -> dict:
    edits = plan_features.overrides(fresh=True)
    return {'features': plan_features.FEATURES, 'defaults': plan_features.defaults(), 'edits': edits,
            'profiles': plan_features.merged(edits), 'cache_seconds': plan_features.CACHE_SECONDS}


@api.get("/plan/profiles")
def plan_profiles(_admin: dict = Depends(current_admin)):
    """What each kind of plan gives (app/service/plan/features.py): config's defaults and the admin's edits."""
    return _plan_profiles()


@api.post("/plan/profiles")
def save_plan_profile(body: PlanProfileBody, _admin: dict = Depends(current_admin)):
    try:
        plan_features.save(body.name, body.features)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return _plan_profiles()


@api.get("/plan/table")
def plan_table_report(_admin: dict = Depends(current_admin)):
    """Every kind of plan in one table: price, delivery, what it gives, its worst AI month (plan_table.py)."""
    return plan_table.plan_table()


@api.post("/plan/rates")
def save_ai_rates(body: RatesBody, _admin: dict = Depends(current_admin)):
    try:
        ai_rates.save(body.rates)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return plan_table.plan_table()


def _channel_plan(conf: dict) -> dict:
    return {**conf, 'grace_hours': channel_plan.GRACE_HOURS,
            'grants': plan_grants.counts(channel_plan.KIND, time.time() - 30 * 86400)}


@api.get("/plan/channels")
def channel_plan_settings(_admin: dict = Depends(current_admin)):
    """Free Bronze for channels (app/service/plan/channels.py): on or off, the list, grants running and of 30 days."""
    return _channel_plan(channel_plan.settings())


@api.post("/plan/channels")
def save_channel_plan(body: ChannelPlanBody, _admin: dict = Depends(current_admin)):
    """Each channel resolved by the Bot API (the bot must be its admin); all or nothing. No channel: off.
    Turning it off with the list as it is resolves nothing: a channel the bot lost must not keep it on."""
    texts = list(dict.fromkeys(t.strip() for t in body.channels if t.strip()))
    current = channel_plan.settings()
    if not body.enabled and texts == [c.get('ref') or str(c['id']) for c in current['channels']]:
        return _channel_plan(channel_plan.save_settings(False, current['channels']))
    resolved, errors = [], []
    for text in texts:
        try:
            channel = channel_plan.resolve(text)
        except ValueError as e:
            errors.append(redact(str(e)))  # a network error names the Bot API's URL, the token in it
            continue
        if all(c['id'] != channel['id'] for c in resolved):
            resolved.append(channel)
    if errors:
        raise HTTPException(status_code=400, detail="; ".join(errors))
    return _channel_plan(channel_plan.save_settings(body.enabled and bool(resolved), resolved))


@api.get("/mail")
def mail_list(_admin: dict = Depends(current_admin)):
    return {"jobs": [mail_jobs.public(job) for job in mail_jobs.list_jobs()]}


@api.get("/mail/{job_id}")
def mail_one(job_id: int, _admin: dict = Depends(current_admin)):
    job = mail_jobs.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    return mail_jobs.public(job)


@api.post("/mail/{job_id}/cancel")
def mail_cancel(job_id: int, _admin: dict = Depends(current_admin)):
    job = mail_jobs.request_cancel(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    return mail_jobs.public(job)


@api.post("/mail/{job_id}/resume")
def mail_resume(job_id: int, _admin: dict = Depends(current_admin)):
    job = mail_jobs.resume(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    if not job.get("can_resume") and job.get("status") != mail_jobs.STATUS_QUEUED:
        raise HTTPException(status_code=409, detail="cannot resume")
    return mail_jobs.public(job)


@api.post("/mail/{job_id}/resolve")
def mail_resolve(job_id: int, body: MailResolution, admin: dict = Depends(current_admin)):
    try:
        job = mail_jobs.resolve_uncertain(job_id, body.token, body.decision, resolved_by=admin["mail"])
    except ValueError:
        raise HTTPException(status_code=409, detail="Статус доставки изменился. Проверьте задачу.")
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    return mail_jobs.public(job)


@api.post("/mail")
def mail_create(
        request: Request,
        message: str = Form(...),
        parse_mode: str = Form(""),
        attachment_type: str = Form(""),
        to_creator_only: str = Form("true"),
        recipients_identifiers: str = Form(""),
        language: str = Form(""),
        variants: str = Form(""),
        attachments: list[UploadFile] = File(default=[]),
        admin: dict = Depends(current_admin)):
    if not message.strip():
        raise HTTPException(status_code=400, detail="message required")
    only_creator = str(to_creator_only).lower() in ("1", "true", "on", "yes")
    files = [f for f in attachments if f is not None and f.filename]
    if len(files) > 8:
        raise HTTPException(status_code=400, detail="too many files")
    if files and attachment_type not in ("image", "audio"):
        raise HTTPException(status_code=400, detail="attachment type required")
    try:
        written = mail_variants.read(variants)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    for lang, text in [("", message), *written["texts"].items()]:
        refused = mail_jobs.too_long(text, parse_mode, with_files=bool(files))
        if refused:
            raise HTTPException(status_code=400, detail="%s: %s" % (lang, refused) if lang else refused)

    # Stage in a private folder, with no SQLite writer lock or runnable job
    # while the upload is incomplete. Only the INSERT publishes the files.
    with ExitStack() as cleanup:
        saved = []
        if files:
            root = os.path.join(config.work_dir, "tmp", "admin_mail")
            os.makedirs(root, exist_ok=True)
            folder = tempfile.mkdtemp(dir=root)
            cleanup.callback(shutil.rmtree, folder)
            for index, upload in enumerate(files):
                name = os.path.basename(upload.filename.replace("\\", "/")).replace("\x00", "")
                if name in ("", ".", ".."):
                    raise HTTPException(status_code=400, detail="invalid filename")
                # Keep the display name for Telegram even for duplicate names.
                directory = os.path.join(folder, str(index))
                os.mkdir(directory)
                path = os.path.join(directory, name)
                with open(path, "xb") as target:
                    size = 0
                    while chunk := upload.file.read(256 * 1024):
                        size += len(chunk)
                        if size > 15 * 1024 * 1024:
                            raise HTTPException(status_code=400, detail="file too large")
                        target.write(chunk)
                saved.append({"path": path, "filename": name})

        job = mail_jobs.enqueue(
            message=message,
            parse_mode=parse_mode,
            attachment_type=attachment_type,
            attachments=saved,
            to_creator_only=only_creator,
            recipients_text=recipients_identifiers,
            language=language.strip() or None,
            created_by=admin["mail"],
            variants=written,
        )
        cleanup.pop_all()
    logger.log(
        "admin mail queued", job["id"], "by", admin["mail"],
        "creator_only", only_creator,
        "ip", _client_ip(request))
    return mail_jobs.public(job)


@app.exception_handler(Exception)
async def generic_error(_request: Request, exc: Exception):
    if isinstance(exc, HTTPException):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    logger.err("admin api:", exc)
    return JSONResponse({"detail": "internal error"}, status_code=500)


app.include_router(api)


# Payment webhooks at the paths the PHP listeners had (webhooks.py): outside /api, no admin session
async def _bounded_body(request: Request, limit: int) -> bytes | None:
    """The request's body, None past `limit` bytes (read no further: a body has no size of its own)."""
    try:
        if int(request.headers.get("content-length") or 0) > limit:
            return None
    except ValueError:
        return None
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            return None
    return bytes(body)


@app.post(webhooks.CRYPTOBOT_PATH)
async def cryptobot_webhook(request: Request):
    body = await _bounded_body(request, webhooks.MAX_BODY)
    if body is None:
        return PlainTextResponse("", status_code=413)
    status, text = await run_in_threadpool(
        webhooks.cryptobot, body, request.headers.get("crypto-pay-api-signature", ""))
    return PlainTextResponse(text, status_code=status)


@app.api_route(webhooks.ROBOKASSA_PATH, methods=["GET", "POST"])
async def robokassa_webhook(request: Request):
    status, text = await run_in_threadpool(
        webhooks.robokassa, dict(request.query_params), _client_ip(request))
    return HTMLResponse(text, status_code=status)


@app.get("/app")
@app.get("/app/")
@app.get("/app/{full_path:path}")
def spa(full_path: str = ""):
    if os.path.isdir(DIST_DIR):
        dist = os.path.abspath(DIST_DIR)
        asset = os.path.abspath(os.path.join(dist, full_path))
        if full_path and (
                asset == dist or asset.startswith(dist + os.sep)
        ) and os.path.isfile(asset):
            return FileResponse(asset)
        index = os.path.join(dist, "index.html")
        if os.path.isfile(index):
            return FileResponse(index)
    raise HTTPException(status_code=503, detail="admin ui is not built")


def serve():
    import uvicorn
    mail_jobs.ensure_table()
    logger.log("admin api listening", "http://%s:%s" % (ADMIN_HOST, ADMIN_PORT))
    uvicorn.run(
        app, host=ADMIN_HOST, port=ADMIN_PORT, log_level="info",
        access_log=False)


if __name__ == "__main__":
    serve()
