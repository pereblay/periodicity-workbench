import aiohttp


class UrlRequester:

    @staticmethod
    async def get(url: str) -> str:
        async with aiohttp.ClientSession() as session:
            async with session.get(url=url) as resp:
                result = await resp.text()
        return result
