"""The Lambda handler, called the way a function URL calls it."""
import base64
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'lambda'))
from lambda_handler import handler  # noqa: E402
from test_server import RAO, ids, ok  # noqa: E402


def event(method, path, headers, body):
    return {'version': '2.0', 'routeKey': '$default', 'rawPath': path, 'rawQueryString': '', 'headers': headers,
            'requestContext': {'domainName': 'abc.lambda-url.us-east-1.on.aws', 'stage': '$default',
                               'http': {'method': method, 'path': path, 'protocol': 'HTTP/1.1', 'sourceIp': '1.2.3.4', 'userAgent': ''}},
            'body': body, 'isBase64Encoded': False}


@pytest.fixture
def lambda_url():
    """A tiny stand-in for AWS: turns web requests into Lambda events, one at a time."""
    class Bridge(BaseHTTPRequestHandler):
        def go(self):
            body = self.rfile.read(int(self.headers.get('Content-Length', 0))).decode()
            headers = {k.lower(): v for k, v in self.headers.items()} | {'host': 'abc.lambda-url.us-east-1.on.aws'}
            out = handler(event(self.command, self.path, headers, body), None)
            data = base64.b64decode(out['body']) if out.get('isBase64Encoded') else out['body'].encode()
            self.send_response(out['statusCode'])
            for k, v in out['headers'].items():
                if k.lower() != 'content-length':
                    self.send_header(k, v)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        do_GET = do_POST = do_DELETE = go

        def log_message(self, *args):
            pass
    web = HTTPServer(('127.0.0.1', 0), Bridge)

    def serve():
        import asyncio
        asyncio.set_event_loop(asyncio.new_event_loop())   # Lambda calls the handler on the thread that imported it
        web.serve_forever()
    threading.Thread(target=serve, daemon=True).start()
    yield f'http://127.0.0.1:{web.server_port}/mcp'
    web.shutdown()


def test_a_real_client_can_plan_through_lambda(lambda_url):
    week = ok('plan_week', lambda_url, profile=RAO)
    assert ids(week) == ids(ok('plan_week', profile=RAO))
    assert ok('grocery_list', lambda_url, profile=RAO)['sections']   # the same warm function answers again


@pytest.mark.parametrize('method', ['GET', 'DELETE'])
def test_other_methods_end_at_once(method):
    assert handler(event(method, '/mcp', {}, ''), None)['statusCode'] == 405
