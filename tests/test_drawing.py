from io import BytesIO

import numpy as np
import pytest
from PIL import Image

from fraktal import Drawing


def pixels(png: bytes) -> np.ndarray:
    return np.array(Image.open(BytesIO(png)))


@pytest.mark.parametrize('zoom, x, y', [(0, -1, 0), (3, -6, -1), (18, -209716, 40600)])
def test_map_and_tile_are_equal(zoom, x, y):
    size = 2.0 / 2 ** zoom
    tile = Drawing.generate_image_wmts_tile(
        {"fractal": "mandelbrot", "style": "default", "zoomlevel": zoom, "x_row": x, "y_row": y})
    image = Drawing.generate_image_wms(
        {"fractal": "mandelbrot", "style": "default", "width": 256, "height": 256,
         "xmin": x * size, "xmax": (x + 1) * size, "ymin": (-y - 1) * size, "ymax": -y * size})
    assert np.array_equal(pixels(tile), pixels(image))


def test_tile_position():
    # the origin is the lower left corner of tile 0/-1
    tile = pixels(Drawing.generate_image_wmts_tile(
        {"fractal": "mandelbrot", "style": "default", "zoomlevel": 0, "x_row": 0, "y_row": -1}))
    assert tile.shape == (256, 256)
    assert tile[-1, 0] == 255   # inside of the set
    assert tile[0, -1] == 0     # far outside
