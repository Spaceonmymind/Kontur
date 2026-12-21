"""Exercise the security boundary over real TCP, not just an ASGI test client."""
import socket
from concurrent.futures import ThreadPoolExecutor
import threading
import time
import uuid

import httpx
import pytest
import uvicorn
from sqlalchemy import text

from kontur.auth import hash_password

pytestmark = pytest.mark.integration
ORIGIN = 'http://127.0.0.1:13000'


def test_real_http_isolation_and_admin(f05_context):
    embedded_client, engine = f05_context
    app = embedded_client.app
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_config=None, log_level='error'))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(.05)
    assert server.started
    url = f'http://127.0.0.1:{port}/api/v1'
    origin = {'origin': ORIGIN}
    try:
        with httpx.Client(base_url=url, headers=origin) as a, httpx.Client(base_url=url, headers=origin) as b, httpx.Client(base_url=url, headers=origin) as admin:
            password = 'real http test password'
            users = []
            for client in (a, b):
                cred = {'email': f'{uuid.uuid4().hex}@example.test', 'password': password}
                assert client.post('/auth/register', json=cred).status_code == 201
                assert client.post('/auth/login', json=cred).status_code == 200
                users.append(client.get('/users/me').json())
            def mutate(client, method, path, body):
                return client.request(method, path, json=body, headers={'x-csrf-token': client.cookies['kontur_csrf']})
            p = mutate(b, 'POST', '/projects', {'name': 'private B'}).json()
            sid = mutate(b, 'POST', f"/projects/{p['id']}/scenarios", {'name': 'secret'}).json()['id']
            vid = mutate(b, 'POST', f"/projects/{p['id']}/versions", {'revision': 2}).json()['id']
            def attempt_update(name):
                return mutate(b, 'PATCH', f"/projects/{p['id']}", {'name': name, 'revision': 2}).status_code
            with ThreadPoolExecutor(max_workers=2) as pool:
                statuses = sorted(pool.map(attempt_update, ['first', 'second']))
            assert statuses == [200, 409]
            assert a.get(f"/projects/{p['id']}").status_code == 404
            assert mutate(a, 'PATCH', f"/projects/{p['id']}", {'name': 'attack', 'revision': 2}).status_code == 404
            assert mutate(a, 'POST', f"/projects/{p['id']}/archive", {'revision': 2}).status_code == 404
            assert a.get(f"/projects/{p['id']}/versions/{vid}").status_code == 404
            assert mutate(a, 'PATCH', f"/projects/{p['id']}/scenarios/{sid}", {'name': 'attack', 'revision': 1}).status_code == 404
            assert mutate(a, 'POST', '/projects', {'name': 'attack', 'owner_id': users[1]['id']}).status_code == 422
            assert a.get('/admin/users').status_code == 403
            admin_email = f'{uuid.uuid4().hex}@example.test'
            with engine.begin() as conn:
                conn.execute(text("INSERT INTO users(id,email,password_hash,role) VALUES (:id,:email,:hash,'ADMIN')"),
                             {'id': uuid.uuid4(), 'email': admin_email, 'hash': hash_password(password)})
            assert admin.post('/auth/login', json={'email': admin_email, 'password': password}).status_code == 200
            assert admin.get(f"/projects/{p['id']}").status_code == 404
            assert mutate(admin, 'PATCH', f"/admin/users/{users[1]['id']}", {'is_active': False}).status_code == 200
            assert b.get('/users/me').status_code == 401
    finally:
        server.should_exit = True
        thread.join(timeout=10)
