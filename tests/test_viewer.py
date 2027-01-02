"""Use the viewer in a real browser and look at the resulting picture."""
import os
import threading
import time
from fractions import Fraction

import pytest
from werkzeug.serving import make_server

import appsrv
from fraktal import Drawing, service

try:
    from playwright.sync_api import Error, sync_playwright
except ImportError:
    # must not be skipped unnoticed on GitHub
    if os.environ.get('CI'):
        raise
    pytest.skip("needs playwright", allow_module_level=True)

SIZE = {"width": 500, "height": 600}

# wait until all tiles are loaded and painted
PAINTED = "() => new Promise(done => { map.once('rendercomplete', () => done()); map.render(); })"
PICTURE = "() => document.querySelector('#map .ol-layer canvas').toDataURL()"
CONSTANT = "() => mapCX === undefined ? null : [mapCX, mapCY]"


@pytest.fixture(scope='module')
def url():
    server = make_server('127.0.0.1', 0, appsrv.app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield 'http://127.0.0.1:%d/' % server.server_port
    server.shutdown()


@pytest.fixture(scope='module')
def browser():
    with sync_playwright() as p:
        browser = None
        # use the browser of playwright, or an installed Chrome
        for options in ({}, {"channel": "chrome"}):
            try:
                browser = p.chromium.launch(**options)
                break
            except Error as error:
                message = str(error)
        if browser is None:
            if os.environ.get('CI'):
                pytest.fail(message)
            pytest.skip("no browser found, run: playwright install chromium")
        yield browser
        browser.close()


@pytest.fixture
def open_page(browser, url):
    contexts = []
    errors = []

    def open_page(address='', **options):
        context = browser.new_context(viewport=SIZE, **options)
        contexts.append(context)
        page = context.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(address if address.startswith('http') else url + address)
        page.evaluate(PAINTED)
        return page

    yield open_page
    for context in contexts:
        context.close()
    assert errors == []


def picture(page) -> str:
    page.evaluate(PAINTED)
    return page.evaluate(PICTURE)


def assert_picture_fits_address(page, open_page):
    """The picture has to be the same as if the address was opened in a new window."""
    new = open_page(page.url)
    same = picture(page) == picture(new)
    new.context.close()
    assert same, "wrong picture for " + page.url


@pytest.mark.parametrize('start', ['', '?formula=julia', '?formula=julia&cx=-0.79&cy=0.135'])
def test_menus_change_the_picture(open_page, start):
    page = open_page(start)
    for attribute, values in (('formula', ['mandelbrot4', 'julia4', 'mandelbrot', 'julia']),
                              ('style', ['rainbow', 'gradient_pink', 'default'])):
        for value in values:
            before = picture(page)
            page.click('[data-%s="%s"]' % (attribute, value))
            assert '%s=%s' % (attribute, value) in page.url
            assert page.locator('[data-%s].active' % attribute).get_attribute('data-' + attribute) == value
            assert picture(page) != before
            assert_picture_fits_address(page, open_page)


def test_right_click_sets_the_constant(open_page):
    page = open_page('?formula=julia')
    before = picture(page)
    page.mouse.click(200, 250, button='right')
    assert page.evaluate(CONSTANT) is not None
    assert picture(page) != before
    assert_picture_fits_address(page, open_page)


def test_back_and_forward(open_page):
    page = open_page()
    steps = [(page.url, picture(page))]
    for action in (lambda: page.click('[data-formula="julia"]'),
                   lambda: page.click('[data-style="rainbow"]'),
                   lambda: page.mouse.click(200, 250, button='right'),
                   lambda: page.click('.ol-zoom-in')):
        action()
        # zooming changes the address at the end of the animation
        page.wait_for_function('address => location.href !== address', arg=steps[-1][0])
        steps.append((page.url, picture(page)))

    for address, expected in reversed(steps[:-1]):
        page.go_back()
        assert page.url == address
        assert picture(page) == expected
    for address, expected in steps[1:]:
        page.go_forward()
        assert page.url == address
        assert picture(page) == expected


def test_unknown_names_and_deep_zoom_in_links(open_page):
    page = open_page('?formula=nope&style=nope&zoom=999&x=1e999&y=abc')
    # the map ends at x = 14
    assert '?x=13.99999' in page.url
    assert '&y=0&zoom=300&formula=mandelbrot&style=default' in page.url


def test_long_press(open_page):
    page = open_page('?formula=julia', has_touch=True, is_mobile=True)
    client = page.context.new_cdp_session(page)

    def touch(kind, *points):
        client.send('Input.dispatchTouchEvent', {
            "type": kind, "touchPoints": [{"x": x, "y": y, "id": i} for i, (x, y) in enumerate(points)]})

    # short tap
    touch('touchStart', (200, 300))
    touch('touchEnd')
    page.wait_for_timeout(700)
    assert page.evaluate(CONSTANT) is None

    # move the map
    touch('touchStart', (200, 300))
    for x in range(210, 260, 10):
        touch('touchMove', (x, 300))
    page.wait_for_timeout(700)
    touch('touchEnd')
    assert page.evaluate(CONSTANT) is None

    # two fingers
    touch('touchStart', (200, 300))
    touch('touchStart', (200, 300), (300, 400))
    page.wait_for_timeout(700)
    touch('touchEnd')
    assert page.evaluate(CONSTANT) is None

    # long press
    touch('touchStart', (200, 300))
    page.wait_for_function('() => mapCX !== undefined')
    touch('touchEnd')
    assert_picture_fits_address(page, open_page)


class SlowTiles:
    """Tiles of zoom level 10 are not finished as long as active is set."""
    active = True
    cancelled = 0


@pytest.fixture
def slow_tiles(monkeypatch):
    slow = SlowTiles()
    generate = Drawing.generate_image_wmts_tile

    def generate_slowly(par, check):
        end = time.monotonic() + 20
        while par["zoomlevel"] == 10 and slow.active and time.monotonic() < end:
            time.sleep(0.02)
            try:
                check()
            except service.Cancelled:
                slow.cancelled += 1
                raise
        return generate(par, check)

    monkeypatch.setattr(Drawing, 'generate_image_wmts_tile', generate_slowly)
    yield slow
    slow.active = False


def test_hidden_tiles_are_aborted(open_page, slow_tiles):
    page = open_page('?x=-0.7453&y=0.1127&zoom=9')
    address, expected = page.url, picture(page)

    page.evaluate("map.getView().setZoom(10)")
    page.wait_for_function("() => location.href.includes('zoom=10') && loadingTiles.size > 0")
    # the server is busy with these tiles
    page.wait_for_timeout(300)
    page.go_back()
    assert page.url == address
    assert picture(page) == expected
    assert slow_tiles.cancelled > 0


def test_aborted_tiles_are_loaded_again(open_page, slow_tiles):
    page = open_page('?x=-0.7453&y=0.1127&zoom=9')
    page.evaluate("map.getView().setZoom(10)")
    page.wait_for_function("() => loadingTiles.size > 0")
    page.evaluate("map.getView().setZoom(9)")
    page.wait_for_function("() => abortedTiles.size > 0")

    # the source is the same, so OpenLayers still knows the aborted tiles
    slow_tiles.active = False
    page.evaluate("map.getView().setZoom(10)")
    page.wait_for_function("() => abortedTiles.size === 0 && loadingTiles.size === 0")
    assert_picture_fits_address(page, open_page)


def test_deepest_zoom(open_page):
    # this point is on the boundary, so there are details at each level
    page = open_page('?x=-0.7746724469356738&y=0.1374292923409169&zoom=45&style=rainbow')
    colors = page.evaluate("""() => {
        const canvas = document.querySelector('#map .ol-layer canvas');
        const data = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
        return new Set(new Uint32Array(data.buffer)).size;
    }""")
    assert colors > 100


# small copy of the set at level 95, see test_perturbation.py
COPY_X = "-0.774672446935673853477457390052888016"
COPY_Y = "0.137429292340914607416330396122916031"
COPY_ZOOM = 95


def test_positions(open_page):
    page = open_page()
    # parse and format again
    for text, zoom, expected in [("0", 0, "0"), ("-0.5", 0, "-0.5"), (".25", 3, "0.25"), ("1e-7", 30, "0.0000001"),
                                 ("-1.5E1", 0, "-15"), ("0.123456789", 0, "0.12346"), ("-0.000001", 0, "0"),
                                 (COPY_X, 300, COPY_X), ("-0.99999999", 0, "-1")]:
        assert page.evaluate("([text, zoom]) => formatPosition(parsePosition(text), zoom)", [text, zoom]) == expected
    for text in ["", "-", ".", "abc", "1,5", "0x10", "NaN", "1e"]:
        assert page.evaluate("text => parsePosition(text) === undefined", text)
    # numbers are converted exactly
    for number in [0, 1, -0.1, 14, 2.0 ** -300, -1.2345e-80, 0.7746724469356738]:
        assert page.evaluate("number => positionToNumber(numberToPosition(number))", number) == number


@pytest.mark.parametrize('zoom', [0, 5, 44, 60, COPY_ZOOM, 300])
def test_addresses_of_tiles_are_exact(open_page, zoom):
    requests = []
    page = open_page()
    page.on('request', lambda request: requests.append(request.url))
    page.goto(page.url.split('?')[0] + '?x=%s&y=%s&zoom=%d' % (COPY_X, COPY_Y, zoom))
    page.evaluate(PAINTED)
    tiles = {tuple(int(v) for v in request.split('.png')[0].split('/')[-3:])
             for request in requests if '/wmts/' in request}
    tile_size = Fraction(2, 2 ** zoom)
    center = (zoom, Fraction(COPY_X) // tile_size, -Fraction(COPY_Y) // tile_size)
    assert center in tiles
    assert all(z == zoom and abs(x - center[1]) < 4 and abs(y - center[2]) < 4 for z, x, y in tiles)


def test_dive(open_page):
    """Zoom by the mouse wheel over so many levels that the origin needs to move."""
    page = open_page('?x=%s&y=%s&zoom=20' % (COPY_X[:10], COPY_Y[:10]))
    origin = page.evaluate("String(originX)")
    place = "([x, y]) => map.getPixelFromCoordinate(" \
            "[parsePosition(x) - originX, parsePosition(y) - originY].map(positionToNumber))"
    # start a bit away from the place
    page.mouse.move(250, 300)
    page.mouse.down()
    page.mouse.move(300, 250, steps=5)
    page.wait_for_timeout(200)
    page.mouse.up()
    for zoom in range(21, 61):
        x, y = page.evaluate(place, [COPY_X, COPY_Y])
        assert 0 < x < 500 and 0 < y < 600
        page.mouse.move(x, y)
        page.mouse.wheel(0, -120)
        page.wait_for_function("zoom => location.href.includes('zoom=' + zoom + '&')", arg=zoom)
    assert page.evaluate("String(originX)") != origin
    assert_picture_fits_address(page, open_page)
    address = page.url
    page.go_back()
    page.go_forward()
    assert page.url == address
    assert_picture_fits_address(page, open_page)

    # the home button shows everything again
    page.click('.ol-zoom-extent button')
    page.wait_for_function("() => location.href.includes('x=0&y=0&zoom=0&')")
