from playwright.async_api import Locator


async def generate_verified_locator(source: Locator) -> tuple[Locator, int]:
    candidate = await source.normalize()
    match_count = await candidate.count()

    if match_count != 1:
        raise RuntimeError(
            f"Generated locator must match one element, but matched {match_count}: "
            f"{candidate}"
        )

    return candidate, match_count
