"""Unit tests for TmdbClient: timeouts, retries and error handling.

No real request leaves the machine. httpx.MockTransport sends every
request to a small Python function instead of the internet, and that
function decides what "TMDB" answers. Each test counts how many requests
arrived, which is how we check whether the client retried or not.
"""

import httpx
import pytest
from tenacity import wait_none

from app.services.tmdb import MAX_ATTEMPTS, TmdbClient, TmdbError, TmdbNotFoundError


def make_client(handler):
    # wait_none() skips the pauses between retries so the tests stay fast.
    transport = httpx.MockTransport(handler)
    return TmdbClient(api_key="test-key", transport=transport, retry_wait=wait_none())


async def test_returns_json_and_sends_the_api_key():
    seen_requests = []

    def handler(request):
        seen_requests.append(request)
        return httpx.Response(200, json={"results": [{"id": 550}]})

    client = make_client(handler)
    data = await client.get_popular(page=2)
    await client.close()

    assert data == {"results": [{"id": 550}]}
    assert len(seen_requests) == 1
    assert seen_requests[0].url.path == "/3/movie/popular"
    assert seen_requests[0].url.params["api_key"] == "test-key"
    assert seen_requests[0].url.params["page"] == "2"


async def test_server_error_is_retried_until_it_succeeds():
    attempts = []

    def handler(request):
        attempts.append(request)
        if len(attempts) == 1:
            return httpx.Response(503)
        return httpx.Response(200, json={"title": "Fight Club"})

    client = make_client(handler)
    data = await client.get_movie(550)
    await client.close()

    assert data == {"title": "Fight Club"}
    assert len(attempts) == 2


async def test_timeout_is_retried_until_it_succeeds():
    attempts = []

    def handler(request):
        attempts.append(request)
        if len(attempts) == 1:
            raise httpx.ReadTimeout("TMDB was too slow", request=request)
        return httpx.Response(200, json={"title": "Fight Club"})

    client = make_client(handler)
    data = await client.get_movie(550)
    await client.close()

    assert data == {"title": "Fight Club"}
    assert len(attempts) == 2


async def test_gives_up_after_the_last_attempt():
    attempts = []

    def handler(request):
        attempts.append(request)
        return httpx.Response(500)

    client = make_client(handler)
    with pytest.raises(TmdbError):
        await client.get_movie(550)
    await client.close()

    assert len(attempts) == MAX_ATTEMPTS


async def test_not_found_is_not_retried():
    attempts = []

    def handler(request):
        attempts.append(request)
        return httpx.Response(404)

    client = make_client(handler)
    with pytest.raises(TmdbNotFoundError):
        await client.get_movie(999999)
    await client.close()

    assert len(attempts) == 1


async def test_bad_api_key_is_not_retried():
    # 401 means our request is wrong. Asking again cannot fix it.
    attempts = []

    def handler(request):
        attempts.append(request)
        return httpx.Response(401)

    client = make_client(handler)
    with pytest.raises(TmdbError) as error_info:
        await client.get_popular()
    await client.close()

    assert len(attempts) == 1
    # A 401 must not be reported as "movie not found".
    assert not isinstance(error_info.value, TmdbNotFoundError)


async def test_poster_url_is_none_when_tmdb_fails():
    def handler(request):
        return httpx.Response(500)

    client = make_client(handler)
    poster_url = await client.get_poster_url(550)
    await client.close()

    assert poster_url is None


async def test_poster_url_is_built_from_poster_path():
    def handler(request):
        return httpx.Response(200, json={"poster_path": "/fight-club.jpg"})

    client = make_client(handler)
    poster_url = await client.get_poster_url(550)
    await client.close()

    assert poster_url == "https://image.tmdb.org/t/p/w500/fight-club.jpg"
