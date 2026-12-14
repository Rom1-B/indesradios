"""GraphQL client against a mocked API."""

from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.indesradios.api import IndesClient

ANSWER = {
    "data": {
        "TitleDiffusions": [
            {"timestamp": "2026-12-14T18:47:24Z", "title": {"title": "BEAUTIFUL DAY", "artist": "U2", "coverUrl": None}},
            {"timestamp": "2026-12-14T18:51:11Z", "title": {"title": "GOODNIGHT ADELINE", "artist": "X", "coverUrl": None}},
        ]
    }
}


async def test_now_playing_bypasses_the_api_cache_with_a_unique_body(hass, aioclient_mock):
    aioclient_mock.post("https://www.ouifm.fr/graphql", json=ANSWER)
    client = IndesClient(async_get_clientsession(hass))
    first = await client.now_playing("www.ouifm.fr", "123")
    await client.now_playing("www.ouifm.fr", "123")
    assert first.title == "GOODNIGHT ADELINE"
    queries = [call[2]["query"] for call in aioclient_mock.mock_calls]
    assert len(queries) == 2 and queries[0] != queries[1]
    assert all(q.startswith("# ") and 'TitleDiffusions(radioStreamId: "123"' in q for q in queries)
