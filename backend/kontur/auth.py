"""Local sessions: opaque random cookies, database revocation, and CSRF tokens."""
import hashlib
import hmac
import re
import secrets
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

router = APIRouter(prefix='/api/v1', tags=['authentication'])
COOKIE = 'kontur_session'
CSRF_COOKIE = 'kontur_csrf'
_KDF_SLOTS = threading.BoundedSemaphore(2)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    if not _KDF_SLOTS.acquire(blocking=False):
        raise HTTPException(503)
    try:
        derived = hashlib.scrypt(password.encode(), salt=salt, n=2**17, r=8, p=1, maxmem=256*1024*1024)
    finally:
        _KDF_SLOTS.release()
    return f'scrypt$131072$8$1${salt.hex()}${derived.hex()}'


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, expected = stored.split('$')
        if (scheme, n, r, p) != ('scrypt', '131072', '8', '1'):
            return False
        if not _KDF_SLOTS.acquire(blocking=False):
            raise HTTPException(503)
        try:
            result = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**17, r=8, p=1,
                                    maxmem=256*1024*1024)
        finally:
            _KDF_SLOTS.release()
        return hmac.compare_digest(result.hex(), expected)
    except (ValueError, TypeError):
        return False


# A missing account still incurs the password KDF; never use this as a real password.
DUMMY_HASH = hash_password(secrets.token_urlsafe(24))


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Credentials(StrictModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=12, max_length=256, repr=False)

    @field_validator('email')
    @classmethod
    def email_valid(cls, value):
        value = value.strip().lower()
        if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', value):
            raise ValueError('invalid email')
        return value


class PasswordChange(StrictModel):
    current_password: str = Field(min_length=1, max_length=256, repr=False)
    new_password: str = Field(min_length=12, max_length=256, repr=False)


class ActiveChange(StrictModel):
    is_active: bool


def audit(conn, event: str, actor=None, object_type=None, object_id=None):
    conn.execute(text('INSERT INTO audit_events(id, actor_id, event_type, object_type, object_id) '
                      'VALUES (:id,:actor,:event,:type,:object)'),
                 dict(id=uuid.uuid4(), actor=actor, event=event, type=object_type, object=object_id))


def require_origin(request: Request):
    if request.headers.get('origin') not in request.app.state.settings.cors_origins:
        raise HTTPException(403)


def current(request: Request):
    token = request.cookies.get(COOKIE)
    if not token or len(token) > 256:
        raise HTTPException(401)
    with request.app.state.engine.connect() as conn:
        row = conn.execute(text('''SELECT u.id, u.email, u.role, s.id AS session_id, s.csrf_hash
            FROM user_sessions s JOIN users u ON u.id=s.user_id
            WHERE s.token_hash=:token AND s.revoked_at IS NULL AND s.expires_at > now()
              AND u.is_active'''), {'token': digest(token)}).mappings().first()
    if not row:
        raise HTTPException(401)
    actor = dict(row)
    if request.method not in ('GET', 'HEAD', 'OPTIONS'):
        require_origin(request)
        csrf = request.headers.get('x-csrf-token', '')
        if not csrf or len(csrf) > 256 or not hmac.compare_digest(digest(csrf), actor['csrf_hash']):
            raise HTTPException(403)
    return actor


def admin(actor=Depends(current)):
    if actor['role'] != 'ADMIN':
        raise HTTPException(403)
    return actor


def limit(request: Request, identity: str, category: str, maximum: int):
    key = f'auth-rate:{category}:{digest(identity)}'
    script = "local n=redis.call('INCR',KEYS[1]); if n==1 then redis.call('EXPIRE',KEYS[1],900) end; return n"
    if request.app.state.redis.eval(script, 1, key) > maximum:
        raise HTTPException(429)


def issue_cookies(response, token, csrf, settings):
    options = dict(secure=settings.cookie_secure, samesite='strict', path='/', max_age=settings.session_seconds)
    response.set_cookie(COOKIE, token, httponly=True, **options)
    response.set_cookie(CSRF_COOKIE, csrf, httponly=False, **options)


@router.post('/auth/register', status_code=201)
def register(data: Credentials, request: Request):
    require_origin(request)
    if not request.app.state.settings.allow_registration:
        raise HTTPException(403)
    limit(request, request.client.host, 'register-ip', 20)
    password_hash = hash_password(data.password)
    uid = uuid.uuid4()
    try:
        with request.app.state.engine.begin() as conn:
            conn.execute(text('INSERT INTO users(id,email,password_hash,role) VALUES (:id,:email,:password,\'USER\')'),
                         dict(id=uid, email=data.email, password=password_hash))
            audit(conn, 'user.registered', uid, 'user', uid)
    except IntegrityError:
        raise HTTPException(409) from None
    return {'id': uid, 'email': data.email, 'role': 'USER'}


@router.post('/auth/login')
def login(data: Credentials, request: Request, response: Response):
    require_origin(request)
    try:
        limit(request, request.client.host, 'login-ip', 50)
        limit(request, data.email, 'login-account', 10)
    except HTTPException:
        with request.app.state.engine.begin() as conn:
            audit(conn, 'auth.login_rate_limited')
        raise
    with request.app.state.engine.connect() as conn:
        user = conn.execute(text('SELECT id,email,role,password_hash,is_active FROM users WHERE email=:email'),
                            {'email': data.email}).mappings().first()
    valid = verify_password(data.password, user['password_hash'] if user else DUMMY_HASH)
    if not user or not user['is_active'] or not valid:
        with request.app.state.engine.begin() as conn:
            audit(conn, 'auth.login_failed')
        raise HTTPException(401)
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    sid = uuid.uuid4()
    with request.app.state.engine.begin() as conn:
        # Lock and recheck active status after the costly KDF.
        active = conn.execute(text('SELECT is_active AND password_hash=:password FROM users WHERE id=:id FOR UPDATE'),
                              {'id': user['id'], 'password': user['password_hash']}).scalar_one()
        if not active:
            raise HTTPException(401)
        conn.execute(text('''INSERT INTO user_sessions(id,user_id,token_hash,csrf_hash,expires_at)
            VALUES (:id,:uid,:token,:csrf,:expires)'''),
            dict(id=sid, uid=user['id'], token=digest(token), csrf=digest(csrf),
                 expires=datetime.now(timezone.utc)+timedelta(seconds=request.app.state.settings.session_seconds)))
        audit(conn, 'auth.login', user['id'], 'session', sid)
    issue_cookies(response, token, csrf, request.app.state.settings)
    return {'id': user['id'], 'email': user['email'], 'role': user['role']}


@router.get('/users/me')
def me(actor=Depends(current)):
    return {k: actor[k] for k in ('id', 'email', 'role')}


@router.post('/auth/logout', status_code=204)
def logout(request: Request, response: Response, actor=Depends(current)):
    with request.app.state.engine.begin() as conn:
        conn.execute(text('UPDATE user_sessions SET revoked_at=now() WHERE id=:id AND revoked_at IS NULL'),
                     {'id': actor['session_id']})
        audit(conn, 'auth.logout', actor['id'], 'session', actor['session_id'])
    response.delete_cookie(COOKIE, path='/')
    response.delete_cookie(CSRF_COOKIE, path='/')


@router.get('/auth/sessions')
def sessions(request: Request, actor=Depends(current)):
    with request.app.state.engine.connect() as conn:
        rows = conn.execute(text('''SELECT id, created_at, expires_at FROM user_sessions WHERE user_id=:id
            AND revoked_at IS NULL AND expires_at > now() ORDER BY created_at DESC LIMIT 100'''),
            {'id': actor['id']}).mappings().all()
    return [{**dict(row), 'current': row['id'] == actor['session_id']} for row in rows]


@router.delete('/auth/sessions/{session_id}', status_code=204)
def revoke_session(session_id: uuid.UUID, request: Request, actor=Depends(current)):
    with request.app.state.engine.begin() as conn:
        updated = conn.execute(text('''UPDATE user_sessions SET revoked_at=now() WHERE id=:sid
            AND user_id=:uid AND revoked_at IS NULL RETURNING id'''),
            {'sid': session_id, 'uid': actor['id']}).scalar_one_or_none()
        if not updated:
            raise HTTPException(404)
        audit(conn, 'auth.session_revoked', actor['id'], 'session', session_id)


@router.post('/auth/sessions/revoke-others', status_code=204)
def revoke_others(request: Request, actor=Depends(current)):
    with request.app.state.engine.begin() as conn:
        conn.execute(text('''UPDATE user_sessions SET revoked_at=now() WHERE user_id=:uid
            AND id<>:sid AND revoked_at IS NULL'''), {'uid': actor['id'], 'sid': actor['session_id']})
        audit(conn, 'auth.sessions_revoked', actor['id'], 'user', actor['id'])


@router.post('/auth/password', status_code=204)
def change_password(data: PasswordChange, request: Request, actor=Depends(current)):
    limit(request, str(actor['id']), 'password', 10)
    with request.app.state.engine.connect() as conn:
        old = conn.execute(text('SELECT password_hash FROM users WHERE id=:id'), {'id': actor['id']}).scalar_one()
    if not verify_password(data.current_password, old):
        raise HTTPException(401)
    new_hash = hash_password(data.new_password)
    with request.app.state.engine.begin() as conn:
        updated = conn.execute(text('''UPDATE users SET password_hash=:new,updated_at=now()
            WHERE id=:id AND password_hash=:old RETURNING id'''),
            {'id': actor['id'], 'old': old, 'new': new_hash}).scalar_one_or_none()
        if not updated:
            raise HTTPException(409)
        conn.execute(text('UPDATE user_sessions SET revoked_at=now() WHERE user_id=:id AND revoked_at IS NULL'),
                     {'id': actor['id']})
        audit(conn, 'auth.password_changed', actor['id'], 'user', actor['id'])


class AdminUser(StrictModel):
    id: uuid.UUID
    email: str
    role: Literal['USER', 'ADMIN']
    is_active: bool
    created_at: datetime


@router.get('/admin/users')
def list_users(
    request: Request,
    limit_count: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    search: str = Query('', max_length=254),
    active: bool | None = None,
    role: Literal['USER', 'ADMIN'] | None = None,
    actor=Depends(admin),
) -> list[AdminUser]:
    with request.app.state.engine.begin() as conn:
        audit(conn, 'admin.users_viewed', actor['id'])
        rows = conn.execute(text('''SELECT id,email,role,is_active,created_at FROM users
            WHERE (strpos(email,lower(:search))>0 OR :search='')
            AND (CAST(:active AS boolean) IS NULL OR is_active=:active)
            AND (CAST(:role AS text) IS NULL OR role=:role)
            ORDER BY created_at DESC,id LIMIT :limit OFFSET :offset'''),
            dict(search=search, active=active, role=role, limit=limit_count, offset=offset)).mappings()
        return [AdminUser(**row) for row in rows]


def lock_admin(conn, actor):
    conn.execute(text('SELECT pg_advisory_xact_lock(648239123)'))
    valid = conn.execute(text('''SELECT EXISTS(SELECT 1 FROM users u JOIN user_sessions s
        ON u.id=s.user_id WHERE u.id=:actor AND u.role='ADMIN' AND u.is_active
        AND s.id=:session AND s.revoked_at IS NULL AND s.expires_at>clock_timestamp())'''),
        dict(actor=actor['id'], session=actor['session_id'])).scalar_one()
    if not valid:
        raise HTTPException(403)


@router.patch('/admin/users/{user_id}')
def set_active(user_id: uuid.UUID, data: ActiveChange, request: Request, actor=Depends(admin)):
    if user_id == actor['id'] and not data.is_active:
        raise HTTPException(409)
    with request.app.state.engine.begin() as conn:
        lock_admin(conn, actor)
        row = conn.execute(text('UPDATE users SET is_active=:active,updated_at=now() WHERE id=:id RETURNING id'),
                           {'id': user_id, 'active': data.is_active}).scalar_one_or_none()
        if not row:
            raise HTTPException(404)
        if not data.is_active:
            conn.execute(text('UPDATE user_sessions SET revoked_at=now() WHERE user_id=:id AND revoked_at IS NULL'),
                         {'id': user_id})
        audit(conn, 'admin.user_activated' if data.is_active else 'admin.user_blocked', actor['id'], 'user', user_id)
    return {'id': user_id, 'is_active': data.is_active}


@router.post('/admin/users/{user_id}/revoke-sessions', status_code=204)
def admin_revoke_sessions(user_id: uuid.UUID, request: Request, actor=Depends(admin)):
    if user_id == actor['id']:
        raise HTTPException(409)
    with request.app.state.engine.begin() as conn:
        lock_admin(conn, actor)
        if conn.execute(text('SELECT id FROM users WHERE id=:id FOR UPDATE'),
                        {'id': user_id}).scalar_one_or_none() is None:
            raise HTTPException(404)
        conn.execute(text('UPDATE user_sessions SET revoked_at=now() WHERE user_id=:id AND revoked_at IS NULL'),
                     {'id': user_id})
        audit(conn, 'admin.sessions_revoked', actor['id'], 'user', user_id)


@router.get('/admin/system')
def system_info(request: Request, actor=Depends(admin)):
    with request.app.state.engine.begin() as conn:
        audit(conn, 'admin.system_viewed', actor['id'])
        db_ready = conn.execute(text('SELECT 1')).scalar_one() == 1
    return {'service': 'kontur', 'api': 'v1', 'database_ready': db_ready}
