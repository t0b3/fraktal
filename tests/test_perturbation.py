import threading
from fractions import Fraction
from io import BytesIO

import numpy as np
import pytest
from PIL import Image

from fraktal import Drawing
from fraktal.functions import Perturbation
from fraktal.functions.Fractal import formulas
from test_formulas import needs_opencl

BITS = 300
ITERATE_MAX = 1000
CONSTANTS = {"julia": -0.79 + 0.135j, "julia4": 0.45 + 0.2j}


def escape_time(formula, x: int, y: int, iterate_max: int = ITERATE_MAX) -> int:
    """Exact version of the formulas, x and y are multiples of 2 ** -BITS"""
    one = 1 << BITS
    if formula.julia:
        zx, zy, cx, cy = x, y, int(Fraction(formula.c.real) * one), int(Fraction(formula.c.imag) * one)
    else:
        zx, zy, cx, cy = 0, 0, x, y
    for k in range(iterate_max):
        for _ in range(formula.squarings):
            zx, zy = (zx * zx - zy * zy) >> BITS, (zx * zy) >> (BITS - 1)
        zx, zy = zx + cx, zy + cy
        if zx * zx + zy * zy >= 4 << (2 * BITS):
            return k
    return iterate_max - 1


def multiply(a: tuple, b: tuple) -> tuple:
    return (a[0] * b[0] - a[1] * b[1]) >> BITS, (a[0] * b[1] + a[1] * b[0]) >> BITS


def find_boundary(formula) -> tuple:
    """Return a point exactly on the boundary of the set, so there are details at each zoom level."""
    one = 1 << BITS
    if formula.julia:
        # the unstable fixed point: z^n - z + c = 0
        n, start, linear, constant = 2 ** formula.squarings, 1.3, -one, formula.c
    elif formula.squarings == 1:
        # the orbit is i, i-1, -i, i-1, -i, ...
        return 0, one
    else:
        # the second value of the orbit is i * c, so all others are the same: c^3 + 1 - i = 0
        n, start, linear, constant = 3, 0.8 + 0.8j, 0, 1 - 1j
    z = (int(start.real * one), int(start.imag * one))
    constant = tuple(int(Fraction(v) * one) for v in (constant.real, constant.imag))
    # Newton's method
    for _ in range(20):
        power = (one, 0)
        for _ in range(n - 1):
            power = multiply(power, z)
        value = multiply(power, z)
        value = [value[k] + constant[k] + (linear * z[k] >> BITS) for k in (0, 1)]
        slope = (n * power[0] + linear, n * power[1])
        norm = (slope[0] ** 2 + slope[1] ** 2) >> BITS
        step = multiply(value, (slope[0], -slope[1]))
        z = tuple(z[k] - (step[k] << BITS) // norm for k in (0, 1))
    return z


def create_formula(fractal: str, iterate_max: int = ITERATE_MAX):
    return formulas[fractal](iterate_max, *([CONSTANTS[fractal]] if fractal in CONSTANTS else []))


@pytest.mark.parametrize('method', [pytest.param('opencl', marks=needs_opencl), 'numpy'])
@pytest.mark.parametrize('zoom', [40, 60, 200])
@pytest.mark.parametrize('fractal', list(formulas))
def test_exact_values(monkeypatch, fractal, zoom, method):
    monkeypatch.setattr('fraktal.functions.Fractal._backend', method)
    formula = create_formula(fractal)
    x, y = find_boundary(formula)
    pixel = 1 << (BITS - 7 - zoom)
    offsets = np.arange(-240, 240, 40)
    expected = np.array([escape_time(formula, x + int(i) * pixel, y + int(j) * pixel)
                         for j in offsets for i in offsets])
    assert len(np.unique(expected)) > 2

    # the reference is outside of the image, like for most tiles
    reference = (Fraction(x + 700 * pixel, 1 << BITS), Fraction(y - 300 * pixel, 1 << BITS))
    size = 2.0 ** (-7 - zoom)
    dq = np.ravel((offsets - 700) * size + 1j * ((offsets + 300) * size)[:, np.newaxis])
    result = formula.calc_perturbation(dq, reference, zoom + 71)
    assert (result != expected).mean() < 0.03


@pytest.mark.parametrize('method', [pytest.param('opencl', marks=needs_opencl), 'numpy'])
def test_small_copy_of_the_set(monkeypatch, method):
    """Orbits next to a small copy are almost periodic, but only the ones inside of it never escape."""
    monkeypatch.setattr('fraktal.functions.Fractal._backend', method)
    zoom = 95
    x = Fraction("-0.774672446935673853477457390052888016")
    y = Fraction("0.137429292340914607416330396122916031")
    formula = create_formula("mandelbrot")
    size = Fraction(1, 2 ** (7 + zoom))
    offsets = np.arange(-240, 240, 30)
    expected = np.array([escape_time(formula, int((x + int(i) * size) * 2 ** BITS), int((y + int(j) * size) * 2 ** BITS))
                         for j in offsets for i in offsets])
    assert 0 < (expected == ITERATE_MAX - 1).mean() < 0.1

    dq = np.ravel((offsets - 500) * float(size) + 1j * ((offsets + 300) * float(size))[:, np.newaxis])
    result = formula.calc_perturbation(dq, (x + 500 * size, y - 300 * size), zoom + 71)
    assert (result != expected).mean() < 0.02


@needs_opencl
@pytest.mark.parametrize('fractal', list(formulas))
def test_same_values_as_normal_formula(fractal):
    # double precision is exact enough here
    formula = create_formula(fractal)
    x, y = (v / (1 << BITS) for v in find_boundary(formula))
    dq = np.ravel(np.linspace(-1, 1, 100) + 1j * np.linspace(1, -1, 100)[:, np.newaxis]) * 1e-3
    for smooth in (False, True):
        normal = formula.calc_fractal_opencl(x + 1j * y + dq, smooth=smooth)
        result = formula.calc_perturbation(dq, (Fraction(x), Fraction(y)), 128, smooth=smooth)
        assert (abs(result.astype(float) - normal) > 0.001).mean() < 0.02


def get_pixels(png: bytes) -> np.ndarray:
    return np.array(Image.open(BytesIO(png)).convert("RGB")).astype(int)


def test_tiles_fit_together():
    # both sides of x = -0.75, these tiles have different references
    zoom = Drawing.PERTURBATION_ZOOM
    column, row = -3 * 2 ** (zoom - 3), -round(0.01 * 2 ** (zoom - 1))
    tiles = [get_pixels(Drawing.generate_image_wmts_tile(
        {"fractal": "mandelbrot", "style": "rainbow", "zoomlevel": zoom, "x_row": column + i, "y_row": row}))
        for i in (-1, 0)]
    size = 2.0 / 2 ** zoom
    image = get_pixels(Drawing.generate_image_wms(
        {"fractal": "mandelbrot", "style": "rainbow", "width": 512, "height": 256, "xmin": (column - 1) * size,
         "xmax": (column + 1) * size, "ymin": (-row - 1) * size, "ymax": -row * size}))
    different = abs(np.concatenate(tiles, axis=1) - image).max(axis=2) > 2
    assert different.mean() < 0.02


def test_reference_is_calculated_once(monkeypatch):
    monkeypatch.setattr(Perturbation, '_references', type(Perturbation._references)())
    calls = []
    calc_orbit = Perturbation.calc_orbit
    monkeypatch.setattr(Perturbation, 'calc_orbit', lambda *args: calls.append(1) or calc_orbit(*args))
    threads = [threading.Thread(target=Drawing.generate_image_wmts_tile, args=(
        {"fractal": "mandelbrot", "style": "default", "zoomlevel": 35, "x_row": i, "y_row": 0},)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(calls) == 1

    # old references are removed
    for i in range(20):
        Drawing.generate_image_wmts_tile(
            {"fractal": "julia", "style": "default", "zoomlevel": 35, "x_row": 8 * i + 2 ** 35, "y_row": 0})
    assert len(Perturbation._references) == Perturbation.MAX_REFERENCES


def test_reference_can_be_stopped():
    def check():
        raise InterruptedError()
    point = (Fraction(0), Fraction(1, 1000))
    with pytest.raises(InterruptedError):
        Perturbation.get_reference(point, None, 1, 128, 100000, check)
    assert (point, None, 1, 128, 100000) not in Perturbation._references
