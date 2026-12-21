import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from kontur.auth import digest, hash_password, verify_password

pytestmark = pytest.mark.integration
ORIGIN = 'http://127.0.0.1:13000'


def test_password_kdf_salted_and_verify():
    first = hash_password('a valid test password')
    second = hash_password('a valid test password')
    assert first != second
    assert verify_password('a valid test password', first)
    assert not verify_password('a wrong test password', first)




def test_registration_login_csrf_logout_and_rbac(f05_context):
    client, engine = f05_context
    email = f'{uuid.uuid4().hex}@example.test'
    data = {'email': email, 'password': 'long unique test passphrase'}
    origin = {'origin': ORIGIN}
    assert client.post('/api/v1/auth/register', json={**data, 'role': 'ADMIN'}, headers=origin).status_code == 422
    assert client.post('/api/v1/auth/register', json=data, headers=origin).status_code == 201
    assert client.post('/api/v1/auth/login', json={**data, 'password': 'incorrect password'}, headers=origin).status_code == 401
    assert client.post('/api/v1/auth/login', json=data, headers=origin).status_code == 200
    assert client.get('/api/v1/users/me').json()['role'] == 'USER'
    assert client.get('/api/v1/admin/users').status_code == 403
    assert client.post('/api/v1/auth/logout', headers=origin).status_code == 403
    token = client.cookies.get('kontur_session')
    csrf = client.cookies.get('kontur_csrf')
    assert client.post('/api/v1/auth/logout', headers={**origin, 'x-csrf-token': csrf}).status_code == 204
    client.cookies.clear()
    client.cookies.set('kontur_session', token)
    assert client.get('/api/v1/users/me').status_code == 401
    with engine.connect() as conn:
        assert conn.execute(text('SELECT revoked_at IS NOT NULL FROM user_sessions WHERE token_hash=:token'),
                            {'token': digest(token)}).scalar_one()


def test_session_expiry_and_password_change(f05_context):
    client, engine = f05_context
    email = f'{uuid.uuid4().hex}@example.test'
    data = {'email': email, 'password': 'old unique test passphrase'}
    origin = {'origin': ORIGIN}
    assert client.post('/api/v1/auth/register', json=data, headers=origin).status_code == 201
    assert client.post('/api/v1/auth/login', json=data, headers=origin).status_code == 200
    csrf = client.cookies.get('kontur_csrf')
    result = client.post('/api/v1/auth/password', json={'current_password': data['password'],
        'new_password': 'new unique test passphrase'}, headers={**origin, 'x-csrf-token': csrf})
    assert result.status_code == 204
    assert client.get('/api/v1/users/me').status_code == 401
    assert client.post('/api/v1/auth/login', json=data, headers=origin).status_code == 401
    assert client.post('/api/v1/auth/login', json={**data, 'password': 'new unique test passphrase'}, headers=origin).status_code == 200
    # Insert an already-expired, otherwise valid session with the test DB owner identity.
    old_token = uuid.uuid4().hex
    with engine.begin() as conn:
        uid = conn.execute(text('SELECT id FROM users WHERE email=:email'), {'email': email}).scalar_one()
        conn.execute(text('''INSERT INTO user_sessions(id,user_id,token_hash,csrf_hash,created_at,expires_at)
            VALUES (:id,:uid,:token,:csrf,:created,:expires)'''),
            {'id': uuid.uuid4(), 'uid': uid, 'token': digest(old_token), 'csrf': digest('x'),
             'created': datetime.now(timezone.utc)-timedelta(days=2),
             'expires': datetime.now(timezone.utc)-timedelta(days=1)})
    client.cookies.clear()
    client.cookies.set('kontur_session', old_token)
    assert client.get('/api/v1/users/me').status_code == 401


def test_rate_limit_and_failed_login_audit(f05_context):
    client, engine = f05_context
    data = {'email': f'{uuid.uuid4().hex}@example.test', 'password': 'incorrect test passphrase'}
    for _ in range(10):
        assert client.post('/api/v1/auth/login', json=data, headers={'origin': ORIGIN}).status_code == 401
    assert client.post('/api/v1/auth/login', json=data, headers={'origin': ORIGIN}).status_code == 429
    with engine.connect() as conn:
        count = conn.execute(text("SELECT count(*) FROM audit_events WHERE event_type='auth.login_failed'"))
        assert count.scalar_one() >= 10
        with pytest.raises(Exception):
            conn.execute(text("UPDATE audit_events SET event_type='changed'"))


def test_login_requires_origin_and_sensitive_fields_hidden(f05_context):
    client, engine = f05_context
    data = {'email': f'{uuid.uuid4().hex}@example.test', 'password': 'long unique test passphrase'}
    assert client.post('/api/v1/auth/register', json=data).status_code == 403
    assert client.post('/api/v1/auth/register', json=data, headers={'origin': ORIGIN}).status_code == 201
    assert client.post('/api/v1/auth/login', json=data, headers={'origin': 'https://evil.example'}).status_code == 403
    response = client.post('/api/v1/auth/login', json=data, headers={'origin': ORIGIN})
    assert response.status_code == 200
    assert 'password' not in response.text and 'token' not in response.text
    cookies = response.headers.get_list('set-cookie')
    assert any('kontur_session=' in c and 'HttpOnly' in c and 'SameSite=strict' in c for c in cookies)
    with engine.connect() as conn:
        stored = conn.execute(text('SELECT password_hash FROM users WHERE email=:email'), data).scalar_one()
        assert stored != data['password'] and stored.startswith('scrypt$')


def test_revoke_other_session_and_own_session(f05_context):
    client, _ = f05_context
    data = {'email': f'{uuid.uuid4().hex}@example.test', 'password': 'long unique test passphrase'}
    origin = {'origin': ORIGIN}
    assert client.post('/api/v1/auth/register', json=data, headers=origin).status_code == 201
    assert client.post('/api/v1/auth/login', json=data, headers=origin).status_code == 200
    first_token = client.cookies.get('kontur_session')
    assert client.post('/api/v1/auth/login', json=data, headers=origin).status_code == 200
    second_token = client.cookies.get('kontur_session')
    csrf = client.cookies.get('kontur_csrf')
    assert len(client.get('/api/v1/auth/sessions').json()) == 2
    assert client.post('/api/v1/auth/sessions/revoke-others', headers={**origin, 'x-csrf-token': csrf}).status_code == 204
    client.cookies.clear()
    client.cookies.set('kontur_session', first_token)
    assert client.get('/api/v1/users/me').status_code == 401
    client.cookies.clear()
    client.cookies.set('kontur_session', second_token)
    sessions = client.get('/api/v1/auth/sessions').json()
    assert len(sessions) == 1 and sessions[0]['current']
    assert client.delete('/api/v1/auth/sessions/' + sessions[0]['id'],
                         headers={**origin, 'x-csrf-token': csrf}).status_code == 204
    assert client.get('/api/v1/users/me').status_code == 401
