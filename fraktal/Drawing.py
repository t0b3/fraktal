import math
import os
from fractions import Fraction
from io import BytesIO
from PIL import Image
import numpy as np
from fraktal.functions.Palette import palettes, smooth_styles
from fraktal.functions.Fractal import formulas


# tiles: size in pixels, and size in the complex plane at zoom level 0
TILE_SIZE = 256
TILE_BASERANGE = 2.0

# double precision is not exact enough from this zoom level on, see functions/Perturbation.py
PERTURBATION_ZOOM = 30
# tiles of a deep zoom level share a reference with the tiles of a square with this side length
REFERENCE_TILES = 8


def filter_dict(d: dict, keys: list):
    return {k: v for k, v in d.items() if k in keys}


# return the number of iterations for a zoom level of the tiles
def get_iterate_max(zoomlevel: int) -> int:
    # TODO: use smart choice for iterate_max
    iterate_max = 2560
    if zoomlevel > 16:
        iterate_max *= 10
    if zoomlevel > 23:
        iterate_max *= 3
    if zoomlevel > 32:
        iterate_max *= 4
    return iterate_max


# return the zoom level of the tiles with the most similar pixel size
def get_zoomlevel(pixelsize: float) -> int:
    return max(0, round(math.log2(TILE_BASERANGE / TILE_SIZE / pixelsize)))


# map iterations to palette entries: 0 and 255 are black, 1 - 254 are repeated
def get_colors(T: np.ndarray, iterate_max: int) -> np.ndarray:
    colors = np.where(T > 0, (T.astype(np.int64) - 1) % 254 + 1, 0)
    colors[T == iterate_max - 1] = 255
    return colors.astype(np.uint8)


# like get_colors, but mix neighbouring palette entries by the fractional part
def get_smooth_colors(T: np.ndarray, iterate_max: int, palette: list) -> np.ndarray:
    # entry 254 is followed by 1
    entries = np.array(palette, np.float64).reshape(-1, 3)[np.r_[1:255, 1]]
    position = T % 254
    index = position.astype(np.intp)
    fraction = (position - index)[:, np.newaxis]
    colors = entries[index] * (1 - fraction) + entries[index + 1] * fraction
    # the last palette entry is the color of the set
    colors[T == iterate_max - 1] = palette[-3:]
    return np.rint(colors).astype(np.uint8)


# return an image based on the position of the upper left corner and the size of a pixel
# reference: point close to the image, which is used for deep zoom levels. The default is the center
def render_image(x: Fraction, y: Fraction, dx: float, dy: float, width: int, height: int,
                 palette: callable, formula: object, iterate_max: int, verbose=False,
                 check: callable = None, smooth: bool = False, reference: tuple = None) -> Image.Image:
    if (verbose):
        import time
        start_main = time.time()
    pixelsize = min(dx, dy)
    deep = get_zoomlevel(pixelsize) >= PERTURBATION_ZOOM
    if not deep:
        reference = (0, 0)
    elif reference is None:
        reference = (x + Fraction(dx) * (width // 2), y - Fraction(dy) * (height // 2))
    # create matrix containing complex plane values, relative to the reference
    real = float(x - reference[0]) + np.arange(width) * dx
    imag = (float(y - reference[1]) - np.arange(height) * dy) * 1j
    C = np.ravel(real + imag[:, np.newaxis]).astype(np.complex128)
    # calc mandelbrot set
    if deep:
        # 64 bits more than needed to distinguish the pixels
        bits = 64 - math.floor(math.log2(pixelsize))
        T = formula.calc_perturbation(C, reference, bits, check, smooth)
    else:
        T = formula.calc_fractal(C, check, smooth)
    if (verbose):
        end_main = time.time()
        secs = end_main - start_main
        print(secs)
    # convert values to image
    if smooth:
        return Image.fromarray(get_smooth_colors(T, iterate_max, palette()).reshape(height, width, 3))
    image: Image.Image = Image.fromarray(get_colors(T, iterate_max).reshape(height, width))
    # this also turns the grayscale image into a palette image
    image.putpalette(palette())
    return image


# image as png stream
def image2png(image: Image) -> bytes:
    f = BytesIO()
    image.save(f, "PNG")
    image.close()
    png = f.getvalue()
    f.close()
    return png


# generate WMS image
# the function check may raise an exception to stop, see calc_fractal
def generate_image_wms(p: dict, check: callable = None) -> bytes:

    # p["fractal"]
    # p["style"]
    # p["width"]
    # p["height"]
    # p["xmin"]
    # p["xmax"]
    # p["ymin"]
    # p["ymax"]
    # and maybe
    # p["c"]

    dx = (p["xmax"] - p["xmin"]) / p["width"]
    dy = (p["ymax"] - p["ymin"]) / p["height"]
    p["iterate_max"] = get_iterate_max(get_zoomlevel(min(dx, dy)))

    palette = palettes(p["iterate_max"])[p["style"]]

    accepted_args = formulas[p["fractal"]]().get_parameters().keys()
    # returns something like ('iterate_max', 'c')
    p2 = filter_dict(p, accepted_args)
    formula = formulas[p["fractal"]](**p2)

    img = render_image(x=Fraction(p["xmin"]),
        y=Fraction(p["ymax"]),
        dx=dx,
        dy=dy,
        width=p["width"],
        height=p["height"],
        palette=palette,
        formula=formula,
        iterate_max=p["iterate_max"],
        check=check,
        smooth=p["style"] in smooth_styles)

    return image2png(img)


# generate WMTS tile
# the function check may raise an exception to stop, see calc_fractal
def generate_image_wmts_tile(p: dict, check: callable = None) -> bytes:
    # p["fractal"]
    # p["style"]
    # p["x_row"]
    # p["y_row"]
    # p["zoomlevel"]
    # and maybe
    # p["c"]

    p["iterate_max"] = get_iterate_max(p["zoomlevel"])

    palette = palettes(p["iterate_max"])[p["style"]]

    tile_range = Fraction(TILE_BASERANGE) / 2 ** p["zoomlevel"]
    pixelsize = float(tile_range / TILE_SIZE)
    # center of the square of tiles
    column, row = (v // REFERENCE_TILES * REFERENCE_TILES + REFERENCE_TILES // 2 for v in (p["x_row"], p["y_row"]))

    accepted_args = formulas[p["fractal"]]().get_parameters().keys()
    # returns something like ('iterate_max', 'c')
    p2 = filter_dict(p, accepted_args)
    formula = formulas[p["fractal"]](**p2)

    img = render_image(x=p["x_row"] * tile_range,
        y=-p["y_row"] * tile_range,
        dx=pixelsize,
        dy=pixelsize,
        width=TILE_SIZE,
        height=TILE_SIZE,
        palette=palette,
        formula=formula,
        iterate_max=p["iterate_max"],
        check=check,
        smooth=p["style"] in smooth_styles,
        reference=(column * tile_range, -row * tile_range))

    return image2png(img)


# render image tile(s)
def generate_image_using_center_point(p: dict) -> Image.Image:
    BASERANGE_Y = 8.0

    # p["fractal"]
    # p["center"]
    # p["width"]
    # p["height"]
    # p["zoomlevel"]
    # p["style"]
    # p["iterate_max"]
    # and maybe
    # p["c"]

    palette = palettes(p["iterate_max"])[p["style"]]

    yrange = BASERANGE_Y / (2 ** p["zoomlevel"])
    xrange = yrange * (p["width"] / p["height"])

    accepted_args = formulas[p["fractal"]]().get_parameters().keys()
    # returns something like ('iterate_max', 'c')
    p2 = filter_dict(p, accepted_args)
    formula = formulas[p["fractal"]](**p2)

    return render_image(x=Fraction(p["center"].real) - Fraction(xrange) / 2,
                        y=Fraction(p["center"].imag) + Fraction(yrange) / 2,
                        dx=xrange / p["width"],
                        dy=yrange / p["height"],
                        width=p["width"],
                        height=p["height"],
                        palette=palette,
                        formula=formula,
                        iterate_max=p["iterate_max"],
                        smooth=p["style"] in smooth_styles)

# draw fractal images for scenes
def draw_scenes(scenes: list, save: bool = True, OUTPUT_PATH = "output", verbose = False):

    # loop over list of scenes (each one contains a scene)
    for i in range(len(scenes)):
        if (verbose):
            import time
            start_main = time.time()
        image = generate_image_using_center_point(scenes[i])
        if save:
            os.makedirs(OUTPUT_PATH, exist_ok=True)
            image.save(OUTPUT_PATH+"/"+"fractal_"+str(i)+".png")
            print("image saved:", i)
        else:
            image.show()
        image.close()
        if (verbose):
            end_main = time.time()
            secs = end_main - start_main
            print(secs)
