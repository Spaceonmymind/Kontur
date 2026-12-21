import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from kontur.auth import hash_password
from test_f05_auth import ORIGIN


pytestmark = pytest.mark.integration


def register(client):
    data = {'email': f'{uuid.uuid4().hex}@example.test', 'password': 'long unique test passphrase'}
    assert client.post('/api/v1/auth/register', json=data, headers={'origin': ORIGIN}).status_code == 201
    assert client.post('/api/v1/auth/login', json=data, headers={'origin': ORIGIN}).status_code == 200
    return data


def headers(client):
    return {'origin': ORIGIN, 'x-csrf-token': client.cookies.get('kontur_csrf')}


def test_ownership_version_isolation_and_concurrency(f05_context):
    client, engine = f05_context
    user_b = register(client)
    project = client.post('/api/v1/projects', json={'name': 'Secret project'}, headers=headers(client))
    assert project.status_code == 201, project.text
    pid = project.json()['id']
    scenario = client.post(f'/api/v1/projects/{pid}/scenarios', json={'name': 'Case B'}, headers=headers(client))
    assert scenario.status_code == 201, scenario.text
    sid = scenario.json()['id']
    version_headers = {**headers(client), 'Idempotency-Key': str(uuid.uuid4())}
    version = client.post(f'/api/v1/projects/{pid}/versions', json={'revision': 2}, headers=version_headers)
    assert version.status_code == 201, version.text
    vid = version.json()['id']
    retry = client.post(f'/api/v1/projects/{pid}/versions', json={'revision': 2}, headers=version_headers)
    assert retry.status_code == 201 and retry.json()['id'] == vid
    assert client.post(f'/api/v1/projects/{pid}/versions', json={'revision': 3}, headers=version_headers).status_code == 409
    snapshot = client.get(f'/api/v1/projects/{pid}/versions/{vid}').json()
    assert snapshot['scenarios'][0]['name'] == 'Case B'
    assert client.patch(f'/api/v1/projects/{pid}/scenarios/{sid}', json={'name': 'Updated', 'revision': 1},
                        headers=headers(client)).status_code == 200
    assert client.get(f'/api/v1/projects/{pid}/versions/{vid}').json()['scenarios'][0]['name'] == 'Case B'
    assert client.patch(f'/api/v1/projects/{pid}', json={'name': 'new', 'revision': 2},
                        headers=headers(client)).status_code == 409
    with pytest.raises(DBAPIError), engine.begin() as conn:
        conn.execute(text('UPDATE project_versions SET name=\'bad\' WHERE id=:id'), {'id': uuid.UUID(vid)})
    with pytest.raises(DBAPIError), engine.begin() as conn:
        conn.execute(text('''INSERT INTO version_scenarios(version_id,scenario_id,name,description,scenario_revision)
          VALUES (:vid,:sid,'bad','',1)'''), {'vid': uuid.UUID(vid), 'sid': uuid.uuid4()})
    with pytest.raises(DBAPIError), engine.begin() as conn:
        conn.execute(text('DELETE FROM version_scenarios WHERE version_id=:id'), {'id': uuid.UUID(vid)})
    with pytest.raises(DBAPIError), engine.begin() as conn:
        conn.execute(text("UPDATE version_scenarios SET name='bad' WHERE version_id=:id"), {'id': uuid.UUID(vid)})
    with pytest.raises(DBAPIError), engine.begin() as conn:
        conn.execute(text('DELETE FROM project_versions WHERE id=:id'), {'id': uuid.UUID(vid)})
    client.cookies.clear()
    register(client)
    assert client.get(f'/api/v1/projects/{pid}').status_code == 404
    assert client.patch(f'/api/v1/projects/{pid}', json={'name': 'bad', 'revision': 3}, headers=headers(client)).status_code == 404
    assert client.post(f'/api/v1/projects/{pid}/archive', json={'revision': 3}, headers=headers(client)).status_code == 404
    assert client.get(f'/api/v1/projects/{pid}/versions/{vid}').status_code == 404
    assert client.get(f'/api/v1/projects/{pid}/history').status_code == 404
    assert client.post(f'/api/v1/projects/{pid}/copy', json={'revision': 3}, headers=headers(client)).status_code == 404
    assert client.post(f'/api/v1/projects/{pid}/versions', json={'revision': 3}, headers=headers(client)).status_code == 404
    assert client.patch(f'/api/v1/projects/{pid}/scenarios/{sid}', json={'name': 'bad', 'revision': 2}, headers=headers(client)).status_code == 404
    assert client.post('/api/v1/projects', json={'name': 'bad', 'owner_id': str(uuid.uuid4())}, headers=headers(client)).status_code == 422
    assert client.get('/api/v1/projects').json()['items'] == []
    client.cookies.clear()
    assert client.post('/api/v1/auth/login', json=user_b, headers={'origin': ORIGIN}).status_code == 200
    current = client.get(f'/api/v1/projects/{pid}').json()
    assert client.post(f'/api/v1/projects/{pid}/archive', json={'revision': current['revision']}, headers=headers(client)).status_code == 200
    assert client.get('/api/v1/projects?archived=true').json()['items'][0]['id'] == pid


def test_admin_block_revokes_and_no_project_bypass(f05_context):
    client, engine = f05_context
    data = register(client)
    uid = client.get('/api/v1/users/me').json()['id']
    pid = client.post('/api/v1/projects', json={'name': 'private'}, headers=headers(client)).json()['id']
    user_cookie = client.cookies.get('kontur_session')
    admin_email = f'{uuid.uuid4().hex}@example.test'
    admin_password = 'administrator test password'
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO users(id,email,password_hash,role) VALUES (:id,:email,:hash,'ADMIN')"),
                     {'id': uuid.uuid4(), 'email': admin_email, 'hash': hash_password(admin_password)})
    client.cookies.clear()
    assert client.post('/api/v1/auth/login', json={'email': admin_email, 'password': admin_password},
                       headers={'origin': ORIGIN}).status_code == 200
    assert client.get(f'/api/v1/projects/{pid}').status_code == 404
    assert client.patch(f'/api/v1/admin/users/{uid}', json={'is_active': False}, headers=headers(client)).status_code == 200
    client.cookies.clear()
    client.cookies.set('kontur_session', user_cookie)
    assert client.get('/api/v1/users/me').status_code == 401
    assert client.post('/api/v1/auth/login', json=data, headers={'origin': ORIGIN}).status_code == 401


def test_search_archive_restore_copy_and_history(f05_context):
    client, _ = f05_context
    register(client)
    a = client.post('/api/v1/projects', json={'name': 'Alpha unique', 'description': 'note'}, headers=headers(client)).json()
    b = client.post('/api/v1/projects', json={'name': 'Beta unique'}, headers=headers(client)).json()
    search = client.get('/api/v1/projects?search=Alpha&sort=name&limit=1').json()['items']
    assert [item['id'] for item in search] == [a['id']]
    assert client.get('/api/v1/projects?sort=oldest&limit=1&offset=1').json()['items'][0]['id'] == b['id']
    archive = client.post(f"/api/v1/projects/{a['id']}/archive", json={'revision': 1}, headers=headers(client))
    assert archive.status_code == 200 and archive.json()['revision'] == 2
    assert client.get('/api/v1/projects?archived=true').json()['items'][0]['id'] == a['id']
    restored = client.post(f"/api/v1/projects/{a['id']}/restore", json={'revision': 2}, headers=headers(client))
    assert restored.status_code == 200 and restored.json()['revision'] == 3
    copied = client.post(f"/api/v1/projects/{a['id']}/copy", json={'revision': 3}, headers=headers(client))
    assert copied.status_code == 201 and copied.json()['id'] != a['id']
    events = client.get(f"/api/v1/projects/{a['id']}/history").json()
    assert {'project.created', 'project.archived', 'project.restored'} <= {e['event_type'] for e in events}
