import asyncio

from playwright.async_api import Browser, Page, Playwright, async_playwright

from runner.inspection import inspect_page, validate_url


class InspectionRunner:
    def __init__(self, page: Page | None = None):
        self.page = page
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._inspection_lock = asyncio.Lock()

    async def _get_page(self) -> Page:
        if self.page is not None and not self.page.is_closed():
            return self.page

        if self._playwright is None:
            self._playwright = await async_playwright().start()

        if self._browser is None or not self._browser.is_connected():
            self._browser = await self._playwright.chromium.launch(headless=False)

        self.page = await self._browser.new_page()
        self.page.set_default_timeout(5_000)
        return self.page

    async def inspect(self, url: str) -> dict[str, object]:
        inspected_url = validate_url(url)

        # One page is shared, so inspections must not navigate it during capture.
        async with self._inspection_lock:
            page = await self._get_page()
            return await inspect_page(page, inspected_url)

    async def close(self) -> None:
        async with self._inspection_lock:
            try:
                if self._browser is not None:
                    await self._browser.close()
            finally:
                if self._playwright is not None:
                    await self._playwright.stop()

                self.page = None
                self._browser = None
                self._playwright = None
