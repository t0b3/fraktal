from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from fraktal.functions import Fractal
from fraktal.functions.Fractal import formulas

try:
    Fractal.get_opencl()
    HAS_OPENCL = True
except Exception:
    HAS_OPENCL = False

needs_opencl = pytest.mark.skipif(not HAS_OPENCL, reason="needs an OpenCL device")


def plane(size: int = 120) -> np.ndarray:
    # odd offset: avoid points exactly on the escape radius
    x = np.linspace(-1.9037, 1.8911, size)
    return np.ravel(x + 1j * x[::-1, np.newaxis])


def reference(fractal: str, q: complex, iterate_max: int) -> int:
    """Plain and slow version of the formulas."""
    f = formulas[fractal](iterate_max)
    z, c = (q, f.c) if fractal.startswith("julia") else (0j, q)
    for k in range(iterate_max):
        if fractal.endswith("4"):
            z = z * z
        z = z * z + c
        if z.real ** 2 + z.imag ** 2 >= 4:
            return k
    return iterate_max - 1


@pytest.mark.parametrize('method', [
    pytest.param('calc_fractal_opencl', marks=needs_opencl), 'calc_fractal_numpy'])
@pytest.mark.parametrize('fractal', list(formulas))
def test_escape_time(fractal, method):
    q = plane(40)
    before = q.copy()
    result = getattr(formulas[fractal](200), method)(q)
    expected = np.array([reference(fractal, complex(v), 200) for v in q])
    # rounding differs slightly between devices
    assert (result != expected).mean() < 0.01
    assert np.array_equal(q, before)


@needs_opencl
@pytest.mark.parametrize('fractal', list(formulas))
def test_implementations_agree(fractal):
    f = formulas[fractal](500)
    different = f.calc_fractal_opencl(plane()) != f.calc_fractal_numpy(plane())
    assert different.mean() < 0.01


@needs_opencl
def test_threads_do_not_mix_up_arguments():
    constants = [complex(-0.8, i / 40) for i in range(16)]

    def render(c):
        return formulas["julia"](300, c).calc_fractal_opencl(plane())

    expected = [render(c) for c in constants]
    with ThreadPoolExecutor(8) as pool:
        for _ in range(5):
            for a, b in zip(expected, pool.map(render, constants)):
                assert np.array_equal(a, b)


def test_fallback_to_numpy(monkeypatch):
    monkeypatch.delenv('FRAKTAL_BACKEND', raising=False)
    monkeypatch.setattr(Fractal, 'cl', None)
    monkeypatch.setattr(Fractal, '_opencl', None)
    monkeypatch.setattr(Fractal, '_backend', None)
    assert Fractal.get_backend() == 'numpy'
    assert formulas["mandelbrot"](10).calc_fractal(np.zeros(4, np.complex128)).tolist() == [9] * 4


def test_backend_is_configurable(monkeypatch):
    monkeypatch.setattr(Fractal, '_backend', None)
    monkeypatch.setenv('FRAKTAL_BACKEND', 'numpy')
    assert Fractal.get_backend() == 'numpy'
    monkeypatch.setattr(Fractal, '_backend', None)
    monkeypatch.setenv('FRAKTAL_BACKEND', 'nope')
    with pytest.raises(ValueError):
        Fractal.get_backend()


class Stopped(Exception):
    pass


@pytest.mark.parametrize('method', [
    pytest.param('calc_fractal_opencl', marks=needs_opencl), 'calc_fractal_numpy'])
def test_calculation_can_be_stopped(method):
    calls = []

    def check():
        calls.append(1)
        if len(calls) == 3:
            raise Stopped()

    # boundary of the set, needs many iterations
    q = 0.36528275102777114 + 0.1j + plane(256) * 1e-9
    with pytest.raises(Stopped):
        getattr(formulas["mandelbrot"](30000), method)(q, check)
    assert len(calls) == 3


@needs_opencl
def test_parts_fit_together():
    # few iterations are calculated at once, many in parts
    q = plane(256)
    a = formulas["mandelbrot"](2560).calc_fractal_opencl(q)
    b = formulas["mandelbrot"](2561).calc_fractal_opencl(q)
    assert np.array_equal(np.where(a == 2559, 0, a), np.where(b >= 2559, 0, b))


@needs_opencl
@pytest.mark.parametrize('fractal', list(formulas))
def test_smooth_implementations_agree(fractal):
    f = formulas[fractal](500)
    difference = abs(f.calc_fractal_opencl(plane(), smooth=True) - f.calc_fractal_numpy(plane(), smooth=True))
    assert (difference > 0.001).mean() < 0.01


@pytest.mark.parametrize('fractal', list(formulas))
def test_smooth_values_have_no_steps(fractal):
    # a line outside of the set, the whole iterations decrease in steps of 1
    q = np.linspace(0.8, 4, 5000) + 0.5j
    f = formulas[fractal](500)
    whole, smooth = f.calc_fractal(q), f.calc_fractal(q, smooth=True)
    assert abs(np.diff(whole.astype(int))).max() == 1
    assert abs(np.diff(smooth)).max() < 0.01
    # both start at the same value, so the colors do not move
    assert abs(smooth - whole - 0.5).max() < 1


@pytest.mark.parametrize('installed, variables, expected', [
    (False, {}, 'fraktal[pocl]'),
    (True, {}, 'RUSTICL_ENABLE=radeonsi'),
    (True, {'RUSTICL_ENABLE': 'radeonsi'}, 'RUSTICL_FEATURES=fp64'),
    (True, {'RUSTICL_ENABLE': 'radeonsi', 'RUSTICL_FEATURES': 'fp64'}, 'fraktal[pocl]'),
])
def test_driver_hint(monkeypatch, installed, variables, expected):
    monkeypatch.setattr(Fractal.os.path, 'exists', lambda path: installed)
    for name in ('RUSTICL_ENABLE', 'RUSTICL_FEATURES'):
        monkeypatch.delenv(name, raising=False)
    for name, value in variables.items():
        monkeypatch.setenv(name, value)
    assert expected in Fractal.get_driver_hint()
