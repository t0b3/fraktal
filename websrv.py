import os
from http.server import SimpleHTTPRequestHandler
from urllib import parse
from http.server import ThreadingHTTPServer as HTTPServer

from fraktal import service

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(BASE_DIR, 'app')
CACHE_DIR = os.path.join(BASE_DIR, 'cache')


class MyHandler(SimpleHTTPRequestHandler):
    def __init__(self, request, client_address, server, cache: bool = False):
        self.cache = cache
        # serve static files from the app folder only
        super().__init__(request, client_address, server, directory=APP_DIR)

    def list_directory(self, path):
        self.send_error(403, "Request forbidden")

    def send_image(self, png: bytes):
        self.send_response(200)
        self.send_header("content-type", "image/png")
        self.send_header("content-length", str(len(png)))
        self.send_header("access-control-allow-origin", "*")
        self.end_headers()
        self.wfile.write(png)

    def get_tile(self, path: str) -> bytes:
        # check first, only valid requests may access the cache
        service.parse_tile(path)
        filename = os.path.join(CACHE_DIR, 'wmts', path)
        if (self.cache and os.path.isfile(filename)):
            with open(filename, "rb") as fh:
                return fh.read()
        png = service.get_tile(path)
        if (self.cache):
            os.makedirs(os.path.dirname(filename), exist_ok=True)
            with open(filename, "wb") as fh:
                fh.write(png)
        return png

    def do_GET(self):
        """Respond to a GET request."""
        url = parse.urlsplit(self.path)
        try:
            if (url.path.startswith('/wmts/')):
                self.send_image(self.get_tile(url.path[len('/wmts/'):]))
            elif (url.path in ('/wms', '/wms/')):
                self.send_image(service.get_map(dict(parse.parse_qsl(url.query))))
            else:
                # serve static files, respond with 404 if there is no such file
                super().do_GET()
        except service.RequestError as error:
            self.send_error(error.status, str(error))


# start HTTP server
def start_webservice(server_address = ('127.0.0.1', 8080), server_class=HTTPServer, handler_class=MyHandler):
    httpd = server_class(server_address, handler_class)
    print("listening at http://"+server_address[0]+":"+str(server_address[1]))
    httpd.serve_forever()

if __name__ == "__main__":
    start_webservice()
