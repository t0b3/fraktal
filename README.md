# Fraktal

An interactive viewer for Mandelbrot and Julia fractals. The images are
calculated on the server with OpenCL (or NumPy) and shown as a map in the
browser, so you can pan, zoom and share your favourite places.

## Installation

Python 3.9 or newer is required.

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

Formulas are `mandelbrot`, `julia`, `mandelbrot4` and `julia4`, styles are
`default`, `rainbow` and `gradient_pink`. The deepest zoom level is 40, below that
double precision is not sufficient.

## Development

    pip install -r requirements-dev.txt
    playwright install chromium
    python -m pytest

- `fraktal/functions/Fractal.py`: formulas, `Palette.py`: styles
- `fraktal/Drawing.py`: turns coordinates into images
- `fraktal/service.py`: checks requests, limits and cache
- `appsrv.py`: web server, `app/`: viewer

The viewer contains OpenLayers 10.0.0. `script.js` overrides the private method
`updateElement_` of its scale line, so check the scale after an update.

## License

MIT, see [LICENSE](LICENSE)
