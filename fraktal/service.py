"""Check requests and render the images. Used by the web servers."""
import logging
import math
import os
import re
import threading
import time

from fraktal import Drawing
from fraktal.cache import ImageCache
from fraktal.functions.Fractal import formulas
from fraktal.functions.Palette import palettes

# deepest zoom level of the tiles, keep in sync with script.js
MAX_ZOOM = 300
# the same for WMS images, the numbers of their BBOX are less exact than the address of a tile
MAX_MAP_ZOOM = 40
# longest side of a WMS image in pixels
MAX_SIZE = 2048
# tiles further away from the origin show nothing but background
MAX_TILES_FROM_ORIGIN = 64

# number of images rendered at once, others have to wait
MAX_RENDERS = max(2, os.cpu_count() or 1)
# seconds to wait for a free slot
MAX_WAIT = 60

# the same address always returns the same image, so browsers may keep it for a week
CACHE_CONTROL = "public, max-age=604800"

# part of the cache keys, increase it here and in script.js if the images change
IMAGE_VERSION = 3

logger = logging.getLogger(__name__)

_slots = threading.BoundedSemaphore(MAX_RENDERS)


class RequestError(Exception):
    """The request is invalid."""
    status = 400


class NotFound(RequestError):
    """The requested formula, style or tile does not exist."""
    status = 404


class Busy(RequestError):
    """Too many images are being rendered."""
    status = 503


class Cancelled(RequestError):
    """The client has closed the connection, so nobody will see this response."""
    status = 499


def create_cache():
    """Create the tile cache if the environment variable FRAKTAL_CACHE_DIR is set."""
    directory = os.environ.get("FRAKTAL_CACHE_DIR")
    if not directory:
        return None
    return ImageCache(directory, int(os.environ.get("FRAKTAL_CACHE_MB", "500")) * 1000000)


cache = create_cache()


def _int(value: str, name: str) -> int:
    if not re.fullmatch(r'-?[0-9]{1,100}', value):
        raise RequestError(name + " is not a valid integer")
    return int(value)


def _float(value: str, name: str) -> float:
    try:
        number = float(value)
    except ValueError:
        number = math.nan
    if not math.isfinite(number):
        raise RequestError(name + " is not a valid number")
    return number


def _layer(fractal: str, style: str, c) -> dict:
    """Check formula and style. The constant c is a pair of strings or None."""
    if fractal not in formulas:
        raise NotFound("unknown formula")
    if style not in palettes():
        raise NotFound("unknown style")
    par = {"fractal": fractal, "style": style}
    if c is not None:
        c = complex(_float(c[0], "cx"), _float(c[1], "cy"))
        # ignore the constant if the formula has none
        if "c" in formulas[fractal]().get_parameters():
            par["c"] = c
    return par


def parse_tile(path: str) -> dict:
    """Parse {formula}/{style}[/{cx}/{cy}]/{zoom}/{column}/{row}[.png]"""
    if path.endswith('.png'):
        path = path[:-len('.png')]
    p = path.split('/')
    if len(p) == 5:
        c = None
    elif len(p) == 7:
        c = ('0', '0') if p[2] == 'undefined' else (p[2], p[3])
    else:
        raise NotFound("not a tile")

    par = _layer(p[0], p[1], c)
    par["zoomlevel"] = _int(p[-3], "zoom")
    par["x_row"] = _int(p[-2], "column")
    par["y_row"] = _int(p[-1], "row")
    if not 0 <= par["zoomlevel"] <= MAX_ZOOM:
        raise NotFound("zoom has to be between 0 and " + str(MAX_ZOOM))
    limit = MAX_TILES_FROM_ORIGIN * 2 ** par["zoomlevel"]
    if max(abs(par["x_row"]), abs(par["y_row"])) > limit:
        raise NotFound("tile is out of range")
    return par


def parse_map(args) -> dict:
    """Parse the parameters of a WMS GetMap request."""
    p = {k.upper(): v for k, v in args.items()}
    if p.get("REQUEST", "GetMap").lower() != "getmap":
        raise RequestError("only GetMap is supported")
    for key in ("LAYERS", "STYLES", "WIDTH", "HEIGHT", "BBOX"):
        if key not in p:
            raise RequestError(key + " is missing")
    if ("CX" in p) != ("CY" in p):
        raise RequestError("CX and CY have to be used together")

    par = _layer(p["LAYERS"], p["STYLES"], (p["CX"], p["CY"]) if "CX" in p else None)
    par["width"] = _int(p["WIDTH"], "WIDTH")
    par["height"] = _int(p["HEIGHT"], "HEIGHT")
    if not (1 <= par["width"] <= MAX_SIZE and 1 <= par["height"] <= MAX_SIZE):
        raise RequestError("WIDTH and HEIGHT have to be between 1 and " + str(MAX_SIZE))
    bbox = p["BBOX"].split(',')
    if len(bbox) != 4:
        raise RequestError("BBOX needs 4 numbers")
    par["xmin"], par["ymin"], par["xmax"], par["ymax"] = (_float(v, "BBOX") for v in bbox)
    if not (par["xmin"] < par["xmax"] and par["ymin"] < par["ymax"]):
        raise RequestError("BBOX is empty")
    limit = MAX_TILES_FROM_ORIGIN * Drawing.TILE_BASERANGE
    if max(abs(par[key]) for key in ("xmin", "ymin", "xmax", "ymax")) > limit:
        raise RequestError("BBOX is out of range")
    pixelsize = min((par["xmax"] - par["xmin"]) / par["width"],
                    (par["ymax"] - par["ymin"]) / par["height"])
    if Drawing.get_zoomlevel(pixelsize) > MAX_MAP_ZOOM:
        raise RequestError("BBOX is too small")
    return par


def _render(generate: callable, par: dict, is_cancelled: callable) -> bytes:
    def check():
        if is_cancelled():
            raise Cancelled("cancelled")

    end = time.monotonic() + MAX_WAIT
    while not _slots.acquire(timeout=min(0.2, MAX_WAIT)):
        check()
        if time.monotonic() > end:
            raise Busy("too many requests, try again later")
    try:
        return generate(par, check)
    finally:
        _slots.release()


# the function is_cancelled tells if the client is still waiting for the image
def get_tile(path: str, is_cancelled: callable = lambda: False) -> bytes:
    par = parse_tile(path)
    if cache is None:
        return _render(Drawing.generate_image_wmts_tile, par, is_cancelled)
    # use the checked parameters as key, so there is one file for all spellings of an address
    key = repr((IMAGE_VERSION, sorted(par.items())))
    png = cache.get(key)
    if png is None:
        png = _render(Drawing.generate_image_wmts_tile, par, is_cancelled)
        try:
            cache.put(key, png)
        except OSError as error:
            logger.warning("can not write to the tile cache: %s", error)
    return png


def get_map(args, is_cancelled: callable = lambda: False) -> bytes:
    return _render(Drawing.generate_image_wms, parse_map(args), is_cancelled)
