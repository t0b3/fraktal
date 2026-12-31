from flask import Flask, Response, request, send_from_directory

from fraktal import service


app = Flask(__name__)


def image_response(png: bytes) -> Response:
    resp = Response(png, mimetype='image/png')
    resp.headers['Cache-Control'] = service.CACHE_CONTROL
    resp.access_control_allow_origin = '*'
    return resp


@app.errorhandler(service.RequestError)
def request_error(error):
    resp = Response(str(error) + '\n', status=error.status, mimetype='text/plain')
    resp.access_control_allow_origin = '*'
    return resp


@app.route('/', defaults={'filename': 'index.html'})
@app.route('/<path:filename>')
def srv_app(filename):
    resp = send_from_directory('app', filename)
    resp.access_control_allow_origin = '*'
    return resp


@app.route('/wmts/<path:path>')
def wmts(path):
    return image_response(service.get_tile(path))


@app.route('/wms/')
def wms():
    return image_response(service.get_map(request.args))


if __name__ == "__main__":
    app.run()
