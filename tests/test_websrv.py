import functools
import http.client
import threading
from http.server import ThreadingHTTPServer

import pytest

import websrv


@pytest.fixture
def serve():
    """Start websrv on a free port, return a function to send requests."""
    servers = []

    def start(**kwargs):
        handler = functools.partial(websrv.MyHandler, **kwargs)
        httpd = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        servers.append(httpd)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()

        def request(path, method='GET'):
            conn = http.client.HTTPConnection('127.0.0.1', httpd.server_port)
            conn.request(method, path)
            resp = conn.getresponse()
            body = resp.read()
            conn.close()
            return resp, body
        return request

    yield start
    for httpd in servers:
        httpd.shutdown()
        httpd.server_close()


@pytest.mark.parametrize('path', ['/', '/?x=1', '/index.html', '/manifest.json', '/assets/js/script.js'])
def test_app_files_are_served(serve, path):
    assert serve()(path)[0].status == 200


@pytest.mark.parametrize('method', ['GET', 'HEAD'])
@pytest.mark.parametrize('path', ['/assets/../../websrv.py', '/assets/%2e%2e/%2e%2e/websrv.py',
                                  '/../websrv.py', '/websrv.py', '/about/'])
def test_other_files_are_not_served(serve, method, path):
    assert serve()(path, method)[0].status == 404


def test_directories_are_not_listed(serve):
    assert serve()('/assets/')[0].status == 403


def test_cached_tile_is_served_again(serve, tmp_path, monkeypatch):
    monkeypatch.setattr(websrv, 'CACHE_DIR', str(tmp_path))
    request = serve(cache=True)
    first = request('/wmts/mandelbrot/default/0/4/4.png')
    second = request('/wmts/mandelbrot/default/0/4/4.png')
    assert (first[0].status, second[0].status) == (200, 200)
    assert first[1] == second[1]
    assert len(list(tmp_path.rglob('*.png'))) == 1


@pytest.mark.parametrize('path, status', [
    ('/wmts/nope/default/0/0/0.png', 404),
    ('/wmts/../../websrv.py', 404),
    ('/wms/?LAYERS=mandelbrot', 400),
    ('/wms/?LAYERS=mandelbrot&STYLES=default&WIDTH=8&HEIGHT=8&BBOX=-2,-2,2,2', 200),
])
def test_status_of_image_requests(serve, path, status):
    assert serve(cache=True)(path)[0].status == status
