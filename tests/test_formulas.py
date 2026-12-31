import numpy as np
import pytest

from fraktal.functions.Fractal import formulas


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


@pytest.mark.parametrize('method', ['calc_fractal_opencl', 'calc_fractal_numpy'])
@pytest.mark.parametrize('fractal', list(formulas))
def test_escape_time(fractal, method):
    q = plane(40)
    before = q.copy()
    result = getattr(formulas[fractal](200), method)(q)
    expected = np.array([reference(fractal, complex(v), 200) for v in q])
    # rounding differs slightly between devices
    assert (result != expected).mean() < 0.01
    assert np.array_equal(q, before)


@pytest.mark.parametrize('fractal', list(formulas))
def test_implementations_agree(fractal):
    f = formulas[fractal](500)
    different = f.calc_fractal_opencl(plane()) != f.calc_fractal_numpy(plane())
    assert different.mean() < 0.01
