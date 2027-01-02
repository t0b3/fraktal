"""Calculate fractals at deep zoom levels, where double precision can not distinguish the pixels.

The orbit Z of one reference point is calculated with high precision. Each pixel only
calculates the difference d of its orbit to it, which is tiny and fits into double precision:

    (Z + d)^2 + c + dc = Z^2 + c + d*(2*Z + d) + dc

If the difference becomes larger than the value itself, the reference is not useful any more. The
pixel then continues at the start of the orbit of the critical point 0 (called rebasing). This
orbit starts with 0, so the difference is the value itself and nothing gets lost.
"""
import threading
from collections import OrderedDict
from fractions import Fraction

import numpy as np

# same build options as the kernel escape_time
KERNEL = """//CL//
#pragma OPENCL EXTENSION cl_khr_fp64 : enable

#if SMOOTH
#define RADIUS_SQUARED 65536.0
typedef double result;
#else
#define RADIUS_SQUARED 4.0
typedef uint result;
#endif

// orbit: orbit of the reference point up to index end, for Julia formulas followed by the one
// of the critical point from critical_start to critical_end
__kernel void perturbation(__global double2 const *dq, __global result *output, uint const maxiter,
                           double2 const reference, __global double2 const *orbit, uint const first_end,
                           uint const critical_start, uint const critical_end)
{
    int gid = get_global_id(0);
#if JULIA
    double2 d = dq[gid];
    double2 const dc = (double2)(0, 0);
#else
    double2 d = (double2)(0, 0);
    double2 const dc = dq[gid];
#endif
    uint m = 0;
    uint end = first_end;

    output[gid] = maxiter-1;

#if !JULIA && SQUARINGS == 1
    // skip the main cardioid and the circle left of it, but not if rounding errors matter
    double2 const c = reference + dc;
    double const x = c.x - 0.25;
    double const y2 = c.y*c.y;
    double const p2 = x*x + y2;
    if (p2*(p2 + x) - 0.25*y2 < -1e-15 || (c.x + 1)*(c.x + 1) + y2 - 0.0625 < -1e-15)
        return;
#endif

    // values to compare with, replaced after 8, 16, 32, ... iterations
    double2 old_d = d;
    double2 old_z = (double2)(0, 0);
    uint next_update = 8;

    for (uint curiter = 0; curiter < maxiter; curiter++) {
        double2 z = orbit[m];
        double2 s = 2*z + d;
        d = (double2)(d.x*s.x - d.y*s.y, d.x*s.y + d.y*s.x);
#if SQUARINGS == 2
        // not written as a loop, because pocl 7.2 compiles it to wrong results
        z = (double2)(z.x*z.x - z.y*z.y, 2*z.x*z.y);
        s = 2*z + d;
        d = (double2)(d.x*s.x - d.y*s.y, d.x*s.y + d.y*s.x);
#endif
        d += dc;
        m++;
        z = orbit[m] + d;

        double const r2 = z.x*z.x + z.y*z.y;
        if (r2 >= RADIUS_SQUARED) {
#if SMOOTH
            output[gid] = fmax(curiter + 1 - log2(log2(r2) / 2) / SQUARINGS, 0.0);
#else
            output[gid] = curiter;
#endif
            break;
        }
        // same value again and the difference does not grow: the orbit is periodic and never escapes
#if JULIA
        if (z.x == old_z.x && z.y == old_z.y && d.x*d.x + d.y*d.y <= old_d.x*old_d.x + old_d.y*old_d.y)
            break;
#else
        // next to small copies of the set the difference may become smaller for a while, so it has to be equal
        if (z.x == old_z.x && z.y == old_z.y && d.x == old_d.x && d.y == old_d.y)
            break;
#endif
        if (curiter == next_update) {
            old_d = d;
            old_z = z;
            next_update *= 2;
        }
        if (m == end || r2 < d.x*d.x + d.y*d.y) {
            d = z;
            m = critical_start;
            end = critical_end;
        }
    }
}
"""


def calc_orbit(z: tuple, c: tuple, squarings: int, bits: int, iterate_max: int,
               check: callable = None) -> np.ndarray:
    """Calculate an orbit with integers, which are multiples of 2 ** -bits."""
    one = 1 << bits
    limit = one << 8
    x, y = (round(v * one) for v in z)
    cx, cy = (round(v * one) for v in c)
    orbit = np.empty(iterate_max + 1, np.complex128)
    orbit[0] = complex(x / one, y / one)
    for k in range(1, iterate_max + 1):
        if check is not None and k % 4096 == 0:
            check()
        for _ in range(squarings):
            x, y = (x * x - y * y) >> bits, (x * y) >> (bits - 1)
        x += cx
        y += cy
        orbit[k] = complex(x / one, y / one)
        # all pixels close to it escape as well, the others are rebased
        if abs(x) > limit or abs(y) > limit:
            return orbit[:k + 1].copy()
    return orbit


class Reference(object):
    """Orbits of a reference point, and of the critical point for Julia formulas."""
    def __init__(self, point: tuple, c, squarings: int, bits: int, iterate_max: int, check: callable = None):
        zero = (Fraction(0), Fraction(0))
        self.point = complex(float(point[0]), float(point[1]))
        if c is None:
            self.orbit = calc_orbit(zero, point, squarings, bits, iterate_max, check)
            self.first_end = self.critical_end = len(self.orbit) - 1
            self.critical_start = 0
        else:
            c = (Fraction(c.real), Fraction(c.imag))
            first = calc_orbit(point, c, squarings, bits, iterate_max, check)
            critical = calc_orbit(zero, c, squarings, bits, iterate_max, check)
            self.orbit = np.concatenate([first, critical])
            self.first_end = len(first) - 1
            self.critical_start = len(first)
            self.critical_end = len(self.orbit) - 1


# the tiles next to each other use the same reference
_references = OrderedDict()
_lock = threading.Lock()
MAX_REFERENCES = 8


def get_reference(point: tuple, c, squarings: int, bits: int, iterate_max: int,
                  check: callable = None) -> Reference:
    key = (point, c, squarings, bits, iterate_max)
    with _lock:
        if key not in _references:
            _references[key] = Reference(*key, check)
            if len(_references) > MAX_REFERENCES:
                _references.popitem(last=False)
        _references.move_to_end(key)
        return _references[key]


def calc_numpy(dq: np.ndarray, reference: Reference, julia: bool, squarings: int, iterate_max: int,
               check: callable = None, smooth: bool = False) -> np.ndarray:
    """Same as the kernel"""
    T = np.full(dq.shape, iterate_max - 1, np.float64 if smooth else np.uint32)
    radius_squared = 65536 if smooth else 4
    # calculate only the points which may still escape
    index = np.arange(dq.size)
    if not julia and squarings == 1:
        c = reference.point + dq
        x, y2 = c.real - 0.25, c.imag ** 2
        r2 = x * x + y2
        index = index[~((r2 * (r2 + x) - 0.25 * y2 < -1e-15) | ((c.real + 1) ** 2 + y2 - 0.0625 < -1e-15))]
        dq = dq[index]
    d = dq if julia else np.zeros_like(dq)
    dc = np.zeros_like(dq) if julia else dq
    m = np.zeros(dq.shape, np.int64)
    end = np.full(dq.shape, reference.first_end)
    old_d, old_z = d, np.zeros_like(dq)
    next_update = 8
    with np.errstate(over='ignore', invalid='ignore'):
        for k in range(iterate_max):
            if not index.size:
                break
            if check is not None and k % 256 == 0:
                check()
            z = reference.orbit[m]
            for _ in range(squarings):
                d = d * (2 * z + d)
                z = z * z
            d = d + dc
            m = m + 1
            z = reference.orbit[m] + d
            r2 = z.real * z.real + z.imag * z.imag
            inside = r2 < radius_squared
            if smooth:
                T[index[~inside]] = np.maximum(k + 1 - np.log2(np.log2(r2[~inside]) / 2) / squarings, 0)
            else:
                T[index[~inside]] = k
            d2 = d.real * d.real + d.imag * d.imag
            # see the comments of the kernel
            grows = d2 > old_d.real * old_d.real + old_d.imag * old_d.imag if julia else d != old_d
            active = inside & ((z != old_z) | grows)
            if k == next_update:
                old_d, old_z = d, z
                next_update *= 2
            rebase = (m == end) | (r2 < d2)
            if rebase.any():
                d = np.where(rebase, z, d)
                m = np.where(rebase, reference.critical_start, m)
                end = np.where(rebase, reference.critical_end, end)
            if not active.all():
                index, d, dc, m, end = index[active], d[active], dc[active], m[active], end[active]
                old_d, old_z = old_d[active], old_z[active]
    return T
