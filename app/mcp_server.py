"""Wingman for Claude Code. Start Wingman first, then open Claude Code in this folder; .mcp.json points here.

It passes calls to the running app, so the same limits hold: no take-off without a person, and stop always works.
"""
import json
import os
import urllib.error
import urllib.request

import anyio
import mcp.types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from .config import token

URL = f'http://127.0.0.1:{os.environ.get("WINGMAN_PORT", 4817)}'


def call(path, data=None):
    request = urllib.request.Request(URL + path, data=None if data is None else json.dumps(data).encode(), headers={'Authorization': f'Bearer {token()}', 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=240) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise ValueError(json.load(error).get('error', 'That did not work.')) from None
    except OSError:
        raise ValueError('Wingman is not running. Start it with ./wingman first.') from None


async def list_tools(context, params):
    try:
        actions = await anyio.to_thread.run_sync(call, '/api/actions')
    except ValueError:      # not running yet: the same list from the code, and every call says how to start it
        from .studio import ACTIONS
        actions = [{'name': a.name, 'description': a.description, 'schema': a.schema} for a in ACTIONS.values() if a.claude]
    tools = [types.Tool(name=a['name'], description=a['description'], inputSchema=a['schema']) for a in actions]
    return types.ListToolsResult(tools=tools)


async def call_tool(context, params):
    try:
        answer = await anyio.to_thread.run_sync(call, '/api/act', {'name': params.name, 'arguments': params.arguments or {}})
    except ValueError as error:
        return types.CallToolResult(content=[types.TextContent(type='text', text=str(error))], isError=True)
    pictures = [types.ImageContent(type='image', data=i, mimeType='image/jpeg') for i in answer['images']]
    result = answer['result']
    text = result if isinstance(result, str) else 'Done.' if result is None else json.dumps(result)
    return types.CallToolResult(content=[*pictures, types.TextContent(type='text', text=text)])


async def run():
    server = Server('wingman', version='1.0.0', on_list_tools=list_tools, on_call_tool=call_tool,
                    instructions='Controls the running Wingman app: a DJI Neo 2, its simulator, or a webcam. Look before you describe. You cannot take off; request_takeoff asks the person.')
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


if __name__ == '__main__':
    anyio.run(run)
