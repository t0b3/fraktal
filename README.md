# Fraktal

An interactive viewer for Mandelbrot and Julia fractals. The images are
calculated on the server with OpenCL (or NumPy) and shown as a map in the
browser, so you can pan, zoom and share your favourite places.

![Julia set in rainbow colors](https://raw.githubusercontent.com/t0b3/fraktal/main/doc/julia.png)

![Details of the Mandelbrot set](https://raw.githubusercontent.com/t0b3/fraktal/main/doc/mandelbrot.png)

- Four formulas and three color styles
- Zoom up to level 300, that is a factor of about 10<sup>90</sup>
- Choose the constant of the Julia formulas by a click into the map
- Works on computers and phones

## Installation

Python 3.13 or newer is required.

    python3 -m venv fraktal-env
    . fraktal-env/bin/activate
    pip install "fraktal[opencl]"

On Windows use `py -m venv fraktal-env` and `fraktal-env\Scripts\activate` for the
first two lines.

| Package | Meaning |
|---|---|
| `fraktal[opencl]` | calculates on the graphics card, needs its OpenCL driver |
| `fraktal[pocl]` | OpenCL on the CPU without a driver, only for Linux on x86-64 |
| `fraktal` | slower NumPy version |

NumPy is also used if no OpenCL device with double precision is found. Fraktal
prints a warning in this case. To show the device in use:

    python -c "from fraktal.functions.Fractal import get_opencl; print(get_opencl().ctx.devices)"

### AMD graphics on Linux

The OpenCL driver of Mesa (package `mesa-opencl-icd` or similar) is disabled by
default. Enable it and its support for double precision before starting Fraktal:

    export RUSTICL_ENABLE=radeonsi RUSTICL_FEATURES=fp64

## Usage

    fraktal

Open http://127.0.0.1:5000/ in your browser. `fraktal --help` lists the options.

- Pan and zoom like on any other map.
- Right click or long press on a point to use it as constant for the Julia
  formulas.
- The address always contains the current view. Share it by mail or QR code.

`python main.py` starts a small desktop program which saves series of images to
`output/`. It is only part of the source code and needs Tk and `pip install appJar`.

### Settings

| Environment variable | Meaning | Default |
|---|---|---|
| `FRAKTAL_BACKEND` | `opencl`, `numpy` or `auto` | `auto` |
| `PYOPENCL_CTX` | OpenCL device, e.g. `0:1` for the second device of the first platform | first graphics card |
| `FRAKTAL_CACHE_DIR` | folder to store tiles in | no cache |
| `FRAKTAL_CACHE_MB` | maximum size of this folder | `500` |

### Public servers

The command `fraktal` starts the development server of Flask. Use a WSGI server for
anything else:

    pip install gunicorn
    gunicorn --threads 8 --timeout 120 fraktal.server:app

## Addresses

- WMTS tiles: `/wmts/{formula}/{style}/{zoom}/{column}/{row}.png`, for Julia
  formulas optionally `/wmts/{formula}/{style}/{cx}/{cy}/{zoom}/{column}/{row}.png`
- WMS images: `/wms/?LAYERS={formula}&STYLES={style}&WIDTH=800&HEIGHT=600&BBOX=-2,-1.5,2,1.5`,
  optionally with `CX` and `CY`

| Name | Formula |
|---|---|
| `mandelbrot` | z² + c, c is the point of the image, starts at 0 |
| `julia` | z² + c, c is constant, starts at the point of the image |
| `mandelbrot4` | z⁴ + c, like `mandelbrot` |
| `julia4` | z⁴ + c, like `julia` |

Styles are `default` (one stripe for each iteration), `rainbow` and `gradient_pink`
(both with continuous colors). Tiles have 256 x 256 pixels.
The deepest zoom level is 300.
WMS images may have up to 2048 x 2048 pixels and the size of the pixels of level 40.

## Development

    git clone https://github.com/t0b3/fraktal.git
    cd fraktal
    python3 -m venv .venv
    . .venv/bin/activate
    pip install -e ".[pocl,test]"
    playwright install chromium
    python -m pytest

`tests/test_viewer.py` uses the viewer in a real browser. These tests are skipped
if neither the browser of Playwright nor Chrome is installed.

- `fraktal/functions/Fractal.py`: formulas, `Perturbation.py`: the same for deep zoom
  levels, `Palette.py`: styles
- `fraktal/Drawing.py`: turns coordinates into images
- `fraktal/service.py`: checks requests, limits and cache
- `fraktal/server.py`: web server, `fraktal/app/`: viewer, `position.js`: exact positions
  for deep zoom levels

`fraktal/app/assets/js/ol.js` is the unmodified file `dist/ol.js` of the npm package
`ol@10.11.0`, `fraktal/app/assets/css/ol.css` is its minified `ol.css`. To update them:

    npm pack ol@latest && tar xzf ol-*.tgz
    cp package/dist/ol.js fraktal/app/assets/js/ol.js
    cp package/LICENSE.md fraktal/app/assets/js/ol.LICENSE.md
    npx esbuild package/ol.css --minify --outfile=fraktal/app/assets/css/ol.css --allow-overwrite

`script.js` overrides the private method `updateElement_` of the scale line at
runtime, so check the scale after an update.

### Release

1. Set `version` in `pyproject.toml` and push the change.
2. Create a release on GitHub with the tag `v` + version, e.g. `v1.0.0`.

GitHub then uploads the package to PyPI. This needs a trusted publisher on PyPI for
the workflow `publish.yml` and the environment `pypi`.

## License

MIT, see [LICENSE](https://github.com/t0b3/fraktal/blob/main/LICENSE). OpenLayers is included under the
BSD 2-Clause license.
