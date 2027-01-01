import logging
import os
import threading

import numpy as np

from fraktal.functions import Perturbation

try:
    import pyopencl as cl
except ImportError:
    cl = None

logger = logging.getLogger(__name__)

# credits to opencl examples https://github.com/inducer/pyopencl/tree/master/examples/demo_mandelbrot.py#L38-L75
# build options: JULIA (0 or 1), SQUARINGS (exponent is 2 ** SQUARINGS) and SMOOTH (0 or 1)
KERNEL = """//CL//
#pragma OPENCL EXTENSION cl_khr_fp64 : enable

#if SMOOTH
// the larger the radius, the more exact is the fractional part
#define RADIUS_SQUARED 65536.0
typedef double result;
#else
#define RADIUS_SQUARED 4.0
typedef uint result;
#endif

__kernel void escape_time(__global double2 const *q, __global result *output,
                          uint const maxiter, double2 const constant_c)
{
    int gid = get_global_id(0);
#if JULIA
    double real = q[gid].x;
    double imag = q[gid].y;
    double2 const c = constant_c;
#else
    double real = 0;
    double imag = 0;
    double2 const c = q[gid];
#endif
    double nreal;

    output[gid] = maxiter-1;

#if !JULIA && SQUARINGS == 1
    // skip the main cardioid and the circle left of it, they never escape
    double const x = c.x - 0.25;
    double const y2 = c.y*c.y;
    double const d2 = x*x + y2;
    if (d2*(d2 + x) < 0.25*y2 || (c.x + 1)*(c.x + 1) + y2 < 0.0625)
        return;
#endif

    // orbit value to compare with, replaced after 8, 16, 32, ... iterations
    double old_real = real;
    double old_imag = imag;
    uint next_update = 8;

    for (uint curiter = 0; curiter < maxiter; curiter++) {
        for (int i = 1; i < SQUARINGS; i++) {
            nreal = real*real - imag*imag;
            imag = 2*real*imag;
            real = nreal;
        }
        nreal = real*real - imag*imag + c.x;
        imag = 2*real*imag + c.y;
        real = nreal;

        double const r2 = real*real + imag*imag;
        if (r2 >= RADIUS_SQUARED) {
#if SMOOTH
            // log2(r2) / 2 is log2 of the absolute value
            output[gid] = fmax(curiter + 1 - log2(log2(r2) / 2) / SQUARINGS, 0.0);
#else
            output[gid] = curiter;
#endif
            break;
        }
        // same value again: the orbit is periodic and never escapes
        if (real == old_real && imag == old_imag)
            break;
        if (curiter == next_update) {
            old_real = real;
            old_imag = imag;
            next_update *= 2;
        }
    }
}
"""


KERNELS = {"escape_time": KERNEL, "perturbation": Perturbation.KERNEL}


def get_driver_hint() -> str:
    """Explain how to get an OpenCL device."""
    # Mesa hides its devices and double precision unless these variables are set
    if os.path.exists("/etc/OpenCL/vendors/rusticl.icd") and not (
            os.environ.get("RUSTICL_ENABLE") and "fp64" in os.environ.get("RUSTICL_FEATURES", "")):
        return ("The OpenCL driver of Mesa is installed, but not enabled. "
                "For AMD graphics set RUSTICL_ENABLE=radeonsi and RUSTICL_FEATURES=fp64")
    return ('Install the OpenCL driver of your graphics card, '
            'or use the CPU on Linux with: pip install "fraktal[pocl]"')


def get_devices() -> list:
    """Return all OpenCL devices."""
    try:
        return [d for p in cl.get_platforms() for d in p.get_devices()]
    except cl.Error:
        # this is an error if there is no driver at all
        return []


def create_context():
    """Create a context on a device which supports double precision."""
    if cl is None:
        raise RuntimeError('pyopencl is not installed. Use: pip install "fraktal[opencl]"')
    if "PYOPENCL_CTX" in os.environ:
        ctx = cl.create_some_context(interactive=False)
        if not all(d.double_fp_config for d in ctx.devices):
            raise RuntimeError("the device chosen by PYOPENCL_CTX has no double precision")
        return ctx
    devices = [d for d in get_devices() if d.double_fp_config]
    if not devices:
        raise RuntimeError("no OpenCL device with double precision found. " + get_driver_hint())
    # prefer graphics cards
    devices.sort(key=lambda d: not d.type & cl.device_type.GPU)
    return cl.Context(devices[:1])


class OpenCL(object):
    """OpenCL context, queue and compiled programs. Creating them is slow, so do it once."""
    def __init__(self):
        self.ctx = create_context()
        self.queue = cl.CommandQueue(self.ctx)
        self.programs = {}
        self.lock = threading.Lock()

    def get_kernel(self, name: str, options: tuple):
        key = (name, options)
        with self.lock:
            if key not in self.programs:
                self.programs[key] = cl.Program(self.ctx, KERNELS[name]).build(list(options))
        # kernels store their arguments, so threads must not share them
        return cl.Kernel(self.programs[key], name)


_opencl = None
_opencl_lock = threading.Lock()


def get_opencl() -> OpenCL:
    global _opencl
    with _opencl_lock:
        if _opencl is None:
            _opencl = OpenCL()
        return _opencl


_backend = None


def get_backend() -> str:
    """Return the backend set by FRAKTAL_BACKEND: opencl, numpy or auto (default)."""
    global _backend
    if _backend is None:
        backend = os.environ.get("FRAKTAL_BACKEND", "auto").lower()
        if backend not in ("auto", "opencl", "numpy"):
            raise ValueError("FRAKTAL_BACKEND has to be opencl, numpy or auto")
        if backend == "auto":
            try:
                get_opencl()
                backend = "opencl"
            except Exception as error:
                logger.warning("OpenCL is not available, use slower NumPy instead: %s", error)
                backend = "numpy"
        _backend = backend
    return _backend


class Mandelbrot(object):
    # exponent of the formula is 2 ** squarings
    squarings = 1
    julia = False
    c = 0j

    def __init__(self, iterate_max: int = 100):
        self.iterate_max = iterate_max

    def get_parameters(self) -> dict:
        return {
            "iterate_max": self.iterate_max,
        }

    # return fractal i.e. depth values as matrix
    # points which do not escape have the value iterate_max - 1
    # smooth: return fractions instead of whole iterations, so there are no steps between them
    # the function check is called repeatedly, it may raise an exception to stop the calculation
    def calc_fractal_opencl(self, q: np.ndarray, check: callable = None, smooth: bool = False) -> np.ndarray:
        """opencl implementation"""
        return self._run_kernel("escape_time", q, [np.complex128(self.c)], check, smooth)

    def _run_kernel(self, name: str, q: np.ndarray, args: list, check: callable, smooth: bool) -> np.ndarray:
        opencl = get_opencl()
        ctx, queue = opencl.ctx, opencl.queue
        output = np.empty(q.shape, dtype=np.float64 if smooth else np.uint32)
        mf = cl.mem_flags
        q_opencl = cl.Buffer(ctx, mf.READ_ONLY | mf.COPY_HOST_PTR, hostbuf=q)
        output_opencl = cl.Buffer(ctx, mf.WRITE_ONLY, output.nbytes)
        args = [cl.Buffer(ctx, mf.READ_ONLY | mf.COPY_HOST_PTR, hostbuf=a) if isinstance(a, np.ndarray) else a
                for a in args]

        kernel = opencl.get_kernel(name, ("-DJULIA=%d" % self.julia, "-DSQUARINGS=%d" % self.squarings,
                                          "-DSMOOTH=%d" % smooth))
        kernel.set_args(q_opencl, output_opencl, np.uint32(self.iterate_max), *args)
        # a running kernel can not be stopped, so calculate in parts. Small parts are only worth it if they are slow
        size = 65536 if self.iterate_max <= 2560 else 4096
        for start in range(0, q.size, size):
            if check is not None:
                check()
            cl.enqueue_nd_range_kernel(queue, kernel, (min(size, q.size - start),), None,
                                       global_work_offset=(start,)).wait()
        cl.enqueue_copy(queue, output, output_opencl).wait()
        return output

    # return fractal i.e. depth values as matrix
    def calc_fractal_numpy(self, q: np.ndarray, check: callable = None, smooth: bool = False) -> np.ndarray:
        """numpy implementation"""
        T = np.full(q.shape, self.iterate_max - 1, np.float64 if smooth else np.uint32)
        radius_squared = 65536 if smooth else 4
        # calculate only the points which may still escape
        index = np.arange(q.size)
        if not self.julia and self.squarings == 1:
            # skip the main cardioid and the circle left of it, they never escape
            x, y2 = q.real - 0.25, q.imag ** 2
            r2 = x * x + y2
            index = index[~((r2 * (r2 + x) < 0.25 * y2) | ((q.real + 1) ** 2 + y2 < 0.0625))]
            q = q[index]
        Z = q.copy() if self.julia else np.zeros_like(q)
        C = np.full_like(q, self.c) if self.julia else q
        # orbit values to compare with, replaced after 8, 16, 32, ... iterations
        old = Z
        next_update = 8
        # points far outside may overflow, they count as escaped
        with np.errstate(over='ignore', invalid='ignore'):
            for k in range(self.iterate_max):
                if check is not None and k % 256 == 0:
                    check()
                for _ in range(self.squarings):
                    Z = Z * Z
                Z = Z + C
                r2 = Z.real * Z.real + Z.imag * Z.imag
                inside = r2 < radius_squared
                if smooth:
                    T[index[~inside]] = np.maximum(
                        k + 1 - np.log2(np.log2(r2[~inside]) / 2) / self.squarings, 0)
                else:
                    T[index[~inside]] = k
                # same value again: the orbit is periodic and never escapes
                active = inside & (Z != old)
                if not active.all():
                    index, Z, C, old = index[active], Z[active], C[active], old[active]
                if not index.size:
                    break
                if k == next_update:
                    old = Z
                    next_update *= 2
        return T

    def calc_fractal(self, q: np.ndarray, check: callable = None, smooth: bool = False) -> np.ndarray:
        if get_backend() == "opencl":
            return self.calc_fractal_opencl(q, check, smooth)
        return self.calc_fractal_numpy(q, check, smooth)

    # same as calc_fractal for deep zoom levels, the points are reference + dq
    # reference: real and imaginary part as Fraction
    # bits: precision of the reference, should be some more than needed for the distance of two points
    def calc_perturbation(self, dq: np.ndarray, reference: tuple, bits: int, check: callable = None,
                          smooth: bool = False) -> np.ndarray:
        ref = Perturbation.get_reference(reference, self.c if self.julia else None, self.squarings,
                                         bits, self.iterate_max, check)
        if get_backend() == "opencl":
            args = [np.complex128(ref.point), ref.orbit, np.uint32(ref.first_end),
                    np.uint32(ref.critical_start), np.uint32(ref.critical_end)]
            return self._run_kernel("perturbation", dq, args, check, smooth)
        return Perturbation.calc_numpy(dq, ref, self.julia, self.squarings, self.iterate_max, check, smooth)


class Julia(Mandelbrot):
    julia = True

    def __init__(self, iterate_max: int = 100, c: complex = -0.8+0.155j):
        super().__init__(iterate_max)
        self.c = c

    def get_parameters(self) -> dict:
        d = super().get_parameters()
        d["c"] = self.c
        return d


class Mandelbrot4(Mandelbrot):
    squarings = 2


class Julia4(Julia):
    squarings = 2


formulas = {"mandelbrot": Mandelbrot,
           "julia": Julia,
           "mandelbrot4": Mandelbrot4,
           "julia4": Julia4}
