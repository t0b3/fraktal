import os
from http.server import SimpleHTTPRequestHandler
from urllib import parse
from http.server import ThreadingHTTPServer as HTTPServer

from fraktal import service

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(BASE_DIR, 'app')


class MyHandler(SimpleHTTPRequestHandler):
    def __init__(self, request, client_address, server):
        # serve static files from the app folder only
        super().__init__(request, client_address, server, directory=APP_DIR)

    def list_directory(self, path):
        self.send_error(403, "Request forbidden")

    def send_image(self, png: bytes):
        self.send_response(200)
        self.send_header("content-type", "image/png")
        self.send_header("content-length", str(len(png)))
        self.send_header("cache-control", service.CACHE_CONTROL)
        self.send_header("access-control-allow-origin", "*")
        self.end_headers()
        self.wfile.write(png)

    def do_GET(self):
        """Respond to a GET request."""
        url = parse.urlsplit(self.path)
        try:
            if (url.path.startswith('/wmts/')):
                self.send_image(service.get_tile(url.path[len('/wmts/'):]))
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
