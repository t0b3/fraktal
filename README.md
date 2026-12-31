# Fraktal

An interactive viewer for Mandelbrot and Julia fractals. The images are
calculated on the server with OpenCL (or NumPy) and shown as a map in the
browser, so you can pan, zoom and share your favourite places.

![Julia set in rainbow colors](doc/julia.png)

![Details of the Mandelbrot set](doc/mandelbrot.png)

- Four formulas and three color styles
- Zoom up to level 40, that is a factor of about 10<sup>12</sup>
- Choose the constant of the Julia formulas by a click into the map
- Works on computers and phones

## Installation

Python 3.13 or newer is required.

    git clone https://github.com/t0b3/fraktal.git
    cd fraktal
    python3 -m venv .venv
    . .venv/bin/activate
    pip install -r requirements.txt

OpenCL also needs a driver for your graphics card. To use the CPU instead,
run `pip install pocl-binary-distribution`. If no OpenCL device
with double precision is found, the slower NumPy version is used.

## Usage

    python appsrv.py

Open http://127.0.0.1:5000/ in your browser.

- Pan and zoom like on any other map.
- Right click or long press on a point to use it as constant for the Julia
  formulas.
- The address always contains the current view. Share it by mail or QR code.

`python main.py` starts a small desktop program which saves series of images to
`output/`. It needs Tk and `pip install appJar`.

### Settings

| Environment variable | Meaning | Default |
|---|---|---|
| `FRAKTAL_BACKEND` | `opencl`, `numpy` or `auto` | `auto` |
| `PYOPENCL_CTX` | OpenCL device, e.g. `0:1` for the second device of the first platform | first graphics card |
| `FRAKTAL_CACHE_DIR` | folder to store tiles in | no cache |
| `FRAKTAL_CACHE_MB` | maximum size of this folder | `500` |

### Public servers

`python appsrv.py` starts the development server of Flask. Use a WSGI server for
anything else:

    pip install gunicorn
    gunicorn --threads 8 --timeout 120 appsrv:app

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
The deepest zoom level is 40, beyond that double precision is not sufficient.
WMS images may have up to 2048 x 2048 pixels.

## Development

    pip install -r requirements-dev.txt
    playwright install chromium
    python -m pytest

`tests/test_viewer.py` uses the viewer in a real browser. These tests are skipped
if neither the browser of Playwright nor Chrome is installed.

- `fraktal/functions/Fractal.py`: formulas, `Palette.py`: styles
- `fraktal/Drawing.py`: turns coordinates into images
- `fraktal/service.py`: checks requests, limits and cache
- `appsrv.py`: web server, `app/`: viewer

`app/assets/js/ol.js` is the unmodified file `dist/ol.js` of the npm package
`ol@10.11.0`, `app/assets/css/ol.css` is its minified `ol.css`. To update them:

    npm pack ol@latest && tar xzf ol-*.tgz
    cp package/dist/ol.js app/assets/js/ol.js
    npx esbuild package/ol.css --minify --outfile=app/assets/css/ol.css --allow-overwrite

`script.js` overrides the private method `updateElement_` of the scale line at
runtime, so check the scale after an update.

## License

MIT, see [LICENSE](LICENSE)
