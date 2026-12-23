"""Runs the MCP server on AWS Lambda behind a function URL. See README.md in this folder."""
import asyncio

from mangum import Mangum
from mcp.server.transport_security import TransportSecuritySettings

from server import server

asyncio.set_event_loop(asyncio.new_event_loop())   # Mangum expects one to exist; newer Pythons no longer make it


def handler(event, context):
    # Every call stands alone. The spec's other methods open a stream or end a session, which would only run up time here.
    if event['requestContext']['http']['method'] != 'POST':
        return {'statusCode': 405, 'headers': {'allow': 'POST', 'content-type': 'text/plain'},
                'body': 'Family meal prep MCP server. Add this address, ending in /mcp, to your AI app.'}
    # A new app each time, since the SDK's can only be started once. The host check guards servers on a home computer;
    # here AWS only delivers requests made to this function's own address.
    app = server.streamable_http_app(stateless_http=True, json_response=True,
                                     transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    return Mangum(app, lifespan='on')(event, context)
