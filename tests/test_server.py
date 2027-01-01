"""Who may talk to Wingman."""
import asyncio

from aiohttp import ClientSession, CookieJar

from app.config import token
from app.server import PHONE, PORT, Server

HOME = f'localhost:{PORT}'      # what a browser on this Mac sends


def serve(check):
    """Runs the real web application on a free local port, without drone, camera or Claude."""
    async def main():
        from aiohttp import web
        server = Server()
        server.man.hub.loop = asyncio.get_running_loop()
        runner = web.AppRunner(server.app())
        await runner.setup()
        site = web.TCPSite(runner, '127.0.0.1', 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        try:
            async with ClientSession(cookie_jar=CookieJar(unsafe=True)) as web_client:
                await check(web_client, f'http://127.0.0.1:{port}', port)
        finally:
            await runner.cleanup()
    asyncio.run(main())


async def status(call):
    async with call as response:
        return response.status


def test_strangers_are_refused():
    async def check(web, url, port):
        assert await status(web.get(url + '/api/library', headers={'Host': HOME})) == 200
        assert await status(web.get(url + '/api/library', headers={'Host': 'evil.example'})) == 403
        act = {'url': url + '/api/act', 'json': {'name': 'stop'}}
        assert await status(web.post(**act, headers={'Host': HOME, 'Origin': f'http://{HOME}'})) == 200
        assert await status(web.post(**act, headers={'Host': HOME, 'Origin': 'https://evil.example'})) == 403
        assert await status(web.post(**act, headers={'Host': HOME, 'Authorization': 'Bearer wrong'})) == 403
        assert await status(web.post(**act, headers={'Host': HOME})) == 403
        assert await status(web.get(url + '/ws', headers={'Host': HOME, 'Origin': 'https://evil.example', 'Upgrade': 'websocket', 'Connection': 'Upgrade'})) == 403
    serve(check)


def test_scripts_with_the_token_act_as_claude():
    async def check(web, url, port):
        me = {'Host': HOME, 'Authorization': f'Bearer {token()}'}
        assert await status(web.post(url + '/api/act', json={'name': 'stop'}, headers=me)) == 200
        for name in ('takeoff', 'approve', 'trust_brake', 'connect'):
            assert await status(web.post(url + '/api/act', json={'name': name}, headers=me)) != 200
    serve(check)


def test_no_way_out_of_the_folders():
    async def check(web, url, port):
        me = {'Host': HOME, 'Authorization': f'Bearer {token()}'}
        for path in ('/media/..%2f..%2fprivate%2ftoken', '/rooms/..%2f..%2fprivate/token', '/rooms/x/..%2f..%2f..%2fetc%2fpasswd', '/..%2fREADME.md'):
            async with web.get(url + path, headers=me) as response:
                body = await response.read()
                assert token().encode() not in body and b'root:' not in body
                assert response.status in (400, 403, 404) or b'<!doctype html' in body[:200].lower()
    serve(check)


def test_the_phone_list_has_no_setup_actions():
    assert not PHONE & {'connect', 'trust_brake', 'room_delete'}
    assert {'stop', 'land'} <= PHONE
