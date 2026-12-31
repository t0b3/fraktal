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


def test_only_the_set_and_the_background_are_black():
    iterations = np.array([0, 1, 254, 255, 256, 511, 512, 2558, 2559])
    colors = Drawing.get_colors(iterations, 2560)
    assert colors.tolist()[:4] == [0, 1, 254, 1]
    assert colors[-1] == 255
    assert not np.isin(colors[1:-1], [0, 255]).any()


def test_scenes_are_saved(tmp_path):
    scene = {"width": 32, "height": 16, "fractal": "julia", "c": -0.79 + 0.135j, "center": 0j,
             "zoomlevel": 1, "iterate_max": 100, "style": "rainbow"}
    folder = tmp_path / "output" / "Julia"
    Drawing.draw_scenes([scene, scene], OUTPUT_PATH=str(folder))
    assert sorted(f.name for f in folder.iterdir()) == ["fractal_0.png", "fractal_1.png"]
    assert Image.open(folder / "fractal_0.png").size == (32, 16)
