def test_live_is_independent(client):
    assert client.get('/health/live').json() == {'status': 'alive'}


def test_ready_with_dependencies(client):
    assert client.get('/health/ready').json() == {'status': 'ready'}


def test_ready_when_database_down(client, monkeypatch):
    def fail():
        raise RuntimeError('secret db host')
    monkeypatch.setattr(client.app.state.engine, 'connect', fail)
    response = client.get('/health/ready')
    assert response.status_code == 503
    assert response.headers['content-type'].startswith('application/problem+json')
    assert 'secret' not in response.text


def test_info_and_request_id(client):
    response = client.get('/api/v1/info')
    assert response.status_code == 200 and response.json()['api'] == 'v1'
    assert response.headers['x-request-id']
    assert response.headers['x-content-type-options'] == 'nosniff'


def test_validation_is_safe_problem(client):
    response = client.get('/api/v1/info?details=malformed-private-value')
    assert response.status_code == 422
    assert response.json()['request_id'] == response.headers['x-request-id']
    assert 'malformed-private-value' not in response.text


def test_internal_error_is_safe(client):
    response = client.get('/test/error')
    assert response.status_code == 500
    assert 'private token' not in response.text and 'Traceback' not in response.text


def test_invalid_host_is_problem(client):
    response = client.get('/health/live', headers={'host': 'evil.example'})
    assert response.status_code == 400
    assert response.headers['content-type'].startswith('application/problem+json')
    assert response.headers['x-content-type-options'] == 'nosniff'


def test_request_limit(client):
    response = client.get('/health/live', headers={'content-length': '1048577'})
    assert response.status_code == 413


def test_404_is_problem(client):
    response = client.get('/not-found')
    assert response.status_code == 404
    assert response.headers['content-type'].startswith('application/problem+json')


def test_chunked_request_rejected(client):
    response = client.get('/health/live', headers={'transfer-encoding': 'chunked'})
    assert response.status_code == 411
