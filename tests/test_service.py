import threading

import pytest

import appsrv
from fraktal import service

MAP = {"LAYERS": "mandelbrot", "STYLES": "default", "WIDTH": "64", "HEIGHT": "32", "BBOX": "-2,-1,2,1"}


@pytest.fixture
def client():
    return appsrv.app.test_client()


@pytest.mark.parametrize('path', ['mandelbrot/default/0/0/0.png', 'mandelbrot/default/0/-1/-1',
                                  'julia/rainbow/0/0/0.png', 'julia4/gradient_pink/-0.79/0.135/1/0/0.png',
                                  'julia/default/undefined/undefined/0/0/0.png'])
def test_tiles(client, path):
    resp = client.get('/wmts/' + path)
    assert resp.status_code == 200
    assert resp.mimetype == 'image/png'
    assert resp.headers['Access-Control-Allow-Origin'] == '*'


@pytest.mark.parametrize('path, status', [
    ('nope/default/0/0/0.png', 404),
    ('mandelbrot/nope/0/0/0.png', 404),
    ('mandelbrot', 404),
    ('WMTSCapabilities.xml', 404),
    ('mandelbrot/default/-1/0/0.png', 404),
    ('mandelbrot/default/99999/0/0.png', 404),
    ('mandelbrot/default/0/99999/0.png', 404),
    ('mandelbrot/default/0/x/0.png', 400),
    ('julia/default/nan/0/0/0/0.png', 400),
    ('julia/default/1e999/0/0/0/0.png', 400),
])
def test_invalid_tiles(client, path, status):
    assert client.get('/wmts/' + path).status_code == status


@pytest.mark.parametrize('path, status', [('/', 200), ('/assets/js/script.js', 200),
                                          ('/assets/../../appsrv.py', 404), ('/appsrv.py', 404)])
def test_static_files(client, path, status):
    assert client.get(path).status_code == status


def test_zoom_limit(client):
    assert client.get('/wmts/mandelbrot/default/300/0/0.png').status_code == 200
    assert client.get('/wmts/mandelbrot/default/301/0/0.png').status_code == 404


def test_constant_is_used_for_julia_only():
    assert service.parse_tile('julia/default/0.1/0.2/0/0/0.png')["c"] == 0.1 + 0.2j
    assert "c" not in service.parse_tile('mandelbrot/default/0.1/0.2/0/0/0.png')


def test_map(client):
    assert client.get('/wms/', query_string=MAP).status_code == 200


@pytest.mark.parametrize('change', [
    {"WIDTH": "0"}, {"WIDTH": "6000"}, {"HEIGHT": "x"}, {"BBOX": "1,2,3"}, {"BBOX": "2,-1,-2,1"},
    {"BBOX": "nan,0,1,1"},
    {"BBOX": "0,0,1e9,1e9"}, {"BBOX": "0,0,1e-300,1e-300"}, {"REQUEST": "GetCapabilities"},
    # CX and CY belong together
    {"LAYERS": "julia", "CX": "0.1"}, {"LAYERS": "julia", "CY": "0.1"},
])
def test_invalid_maps(client, change):
    assert client.get('/wms/', query_string={**MAP, **change}).status_code == 400


def test_missing_parameter(client):
    assert client.get('/wms/').status_code == 400


def test_busy(client, monkeypatch):
    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(service, '_slots', slots)
    monkeypatch.setattr(service, 'MAX_WAIT', 0.01)
    with slots:
        assert client.get('/wmts/mandelbrot/default/0/4/4.png').status_code == 503
        # do not wait for a slot if the client is gone
        monkeypatch.setattr(service, 'MAX_WAIT', 60)
        with pytest.raises(service.Cancelled):
            service.get_tile('mandelbrot/default/0/4/4.png', lambda: True)
    assert client.get('/wmts/mandelbrot/default/0/4/4.png').status_code == 200
