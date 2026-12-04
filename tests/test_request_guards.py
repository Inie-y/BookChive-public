"""Browser-borne attacks on the local server: CORS prefix bypass, DNS rebinding, cross-site writes, tunnel traffic."""
import pytest
from flask import Flask

from api.auth import _is_loopback_request, _request_guard, cors_origin_allowed


@pytest.fixture()
def client():
    app = Flask(__name__)
    app.before_request(_request_guard)

    @app.route('/api/x', methods=['GET', 'POST'])
    def x():
        return {'ok': True}

    return app.test_client()


@pytest.mark.parametrize('origin,allowed', [
    ('http://localhost:8764', True),
    ('http://127.0.0.1', True),
    ('chrome-extension://abcdef', True),
    ('http://localhost.evil.example', False),
    ('http://127.0.0.1.evil.example', False),
    ('https://evil.example', False),
    ('', False),
])
def test_cors_origin_is_an_exact_host_match(origin, allowed):
    assert cors_origin_allowed(origin) is allowed


def test_rebound_host_from_loopback_is_refused(client):
    r = client.get('/api/x', headers={'Host': 'evil.example'}, environ_base={'REMOTE_ADDR': '127.0.0.1'})
    assert r.status_code == 403
    assert client.get('/api/x', headers={'Host': 'localhost:8764'}, environ_base={'REMOTE_ADDR': '127.0.0.1'}).status_code == 200


@pytest.mark.parametrize('origin,headers,status', [
    ('https://evil.example', {}, 403),            # a foreign page writing to localhost
    ('http://localhost.evil.example', {}, 403),   # the prefix trick
    ('http://localhost:8764', {}, 200),           # the app itself
    (None, {}, 200),                              # curl / PC sync / native host send no Origin
])
def test_cross_site_write_is_refused(client, origin, headers, status):
    h = {'Host': 'localhost:8764', **headers}
    if origin:
        h['Origin'] = origin
    assert client.post('/api/x', headers=h, environ_base={'REMOTE_ADDR': '127.0.0.1'}).status_code == status


def test_a_foreign_origin_may_still_read_without_cors_headers(client):
    r = client.get('/api/x', headers={'Host': 'localhost:8764', 'Origin': 'https://evil.example'}, environ_base={'REMOTE_ADDR': '127.0.0.1'})
    assert r.status_code == 200 and 'Access-Control-Allow-Origin' not in r.headers


@pytest.mark.parametrize('proxy_header', ['CF-Connecting-IP', 'X-Forwarded-For', 'CF-Ray'])
def test_tunnel_traffic_is_not_loopback(proxy_header):
    app = Flask(__name__)
    with app.test_request_context('/', headers={proxy_header: '203.0.113.9'}, environ_base={'REMOTE_ADDR': '127.0.0.1'}):
        from flask import request
        assert _is_loopback_request(request) is False
    with app.test_request_context('/', environ_base={'REMOTE_ADDR': '127.0.0.1'}):
        from flask import request
        assert _is_loopback_request(request) is True
