import argparse
import select
import socket

from flask import Flask, Response, request, send_from_directory

from fraktal import service


app = Flask(__name__)


def is_disconnected() -> bool:
    """Tell if the client has closed the connection, i.e. because the tile is not visible any more."""
    # the names used by the servers of Flask and gunicorn, others are not supported
    sock = request.environ.get('werkzeug.socket') or request.environ.get('gunicorn.socket')
    if sock is None:
        return False
    try:
        # a closed connection is readable, but there is no data
        return bool(select.select([sock], [], [], 0)[0]) and sock.recv(1, socket.MSG_PEEK) == b''
    except ConnectionError:
        return True
    except (OSError, ValueError):
        # can not be checked, i.e. an encrypted connection
        return False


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
    return image_response(service.get_tile(path, is_disconnected))


@app.route('/wms/')
def wms():
    return image_response(service.get_map(request.args, is_disconnected))


def main():
    parser = argparse.ArgumentParser(prog="fraktal", description="Interactive viewer for fractals")
    parser.add_argument("--host", default="127.0.0.1", help="address to listen on (default: %(default)s)")
    parser.add_argument("--port", default=5000, type=int, help="port to listen on (default: %(default)s)")
    args = parser.parse_args()
    app.run(args.host, args.port)


if __name__ == "__main__":
    main()
