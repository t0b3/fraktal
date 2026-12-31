import os

import pytest

import appsrv
from fraktal import service
from fraktal.cache import ImageCache


def test_put_and_get(tmp_path):
    cache = ImageCache(str(tmp_path), 1000)
    assert cache.get('a') is None
    cache.put('a', b'image')
    assert cache.get('a') == b'image'
    # another process finds it, too
    assert ImageCache(str(tmp_path), 1000).get('a') == b'image'
    assert ImageCache(str(tmp_path), 1000).size == 5


def test_least_recently_used_images_are_removed(tmp_path):
    cache = ImageCache(str(tmp_path), 1000)
    for i, key in enumerate('abc'):
        cache.put(key, bytes(300))
        os.utime(cache._get_path(key), (i, i))
    # sets the last use to now
    cache.get('a')
    cache.put('d', bytes(300))
    assert [key for key in 'abcd' if cache.get(key)] == ['a', 'c', 'd']
    assert cache.size == 900


@pytest.fixture
def cached_client(tmp_path, monkeypatch):
    monkeypatch.setattr(service, 'cache', ImageCache(str(tmp_path), 10 ** 6))
    return appsrv.app.test_client()


def test_tile_is_rendered_once(cached_client, tmp_path, monkeypatch):
    first = cached_client.get('/wmts/mandelbrot/default/0/4/4.png')
    monkeypatch.setattr(service, '_render', lambda *args: pytest.fail('rendered again'))
    # neither the constant nor the suffix matter
    for path in ('mandelbrot/default/0/4/4.png', 'mandelbrot/default/0.1/0.2/0/4/4'):
        resp = cached_client.get('/wmts/' + path)
        assert (resp.status_code, resp.data) == (200, first.data)
    assert len(list(tmp_path.rglob('*.png'))) == 1


def test_browsers_may_cache_images_only(cached_client):
    assert 'max-age' in cached_client.get('/wmts/mandelbrot/default/0/4/4.png').headers['Cache-Control']
    assert 'Cache-Control' not in cached_client.get('/wmts/nope/default/0/4/4.png').headers


def test_broken_cache_does_not_break_the_server(cached_client, monkeypatch):
    def put(key, data):
        raise OSError('disk full')
    monkeypatch.setattr(service.cache, 'put', put)
    assert cached_client.get('/wmts/mandelbrot/default/0/4/4.png').status_code == 200
