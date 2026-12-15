import asyncio

from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright
from playwright.async_api import Error as PlaywrightError

from runner.inspection import (
    DiscoveredElement,
    capture_preview,
    discover_elements,
    inspect_page,
    validate_url,
)


class PreviewUnavailableError(RuntimeError):
    pass


class InspectionRunner:
    def __init__(self, page: Page | None = None):
        self.page = page
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._inspection_lock = asyncio.Lock()
        self._active_inspection_id: str | None = None
        self._element_ids: dict[str, str] = {}
        self._discovered_elements: list[DiscoveredElement] = []
        self._last_view: dict[str, object] | None = None

    async def _get_page(self) -> Page:
        if self.page is not None and not self.page.is_closed():
            return self.page

        if self._playwright is None:
            self._playwright = await async_playwright().start()

        if self._browser is None or not self._browser.is_connected():
            self._browser = await self._playwright.chromium.launch(headless=False)

        if self._context is None or self._context not in self._browser.contexts:
            self._context = await self._browser.new_context()

        self.page = await self._context.new_page()
        self.page.set_default_timeout(5_000)
        return self.page

    async def inspect(
        self,
        url: str,
        inspection_id: str | None = None,
    ) -> dict[str, object]:
        inspected_url = validate_url(url)

        # One page is shared, so inspections must not navigate it during capture.
        async with self._inspection_lock:
            self._active_inspection_id = None
            page = await self._get_page()
            element_ids = {}
            discovered: list[DiscoveredElement] = []
            try:
                result = await inspect_page(page, inspected_url, element_ids, discovered_out=discovered)
            except PlaywrightError:
                # An error-page navigation can still be pending. Replace only our tab,
                # retaining the Chromium context and leaving borrowed pages open.
                if self._browser is not None:
                    self.page = None
                    try:
                        await page.close()
                    except PlaywrightError:
                        pass
                raise

            self._element_ids = element_ids
            self._discovered_elements = discovered
            self._last_view = result
            self._active_inspection_id = inspection_id
            return result

    async def refresh_preview(
        self,
        inspection_id: str,
        scroll_delta_x: float = 0,
        scroll_delta_y: float = 0,
    ) -> dict[str, object]:
        async with self._inspection_lock:
            if (
                self.page is None
                or self.page.is_closed()
                or self._active_inspection_id != inspection_id
            ):
                raise PreviewUnavailableError(
                    "This inspection is no longer open in Chromium. Inspect the URL again."
                )

            page = self.page

            if scroll_delta_x or scroll_delta_y:
                await page.evaluate(
                    """({x, y}) => window.scrollBy({
                        left: x, top: y, behavior: 'instant'
                    })""",
                    {"x": scroll_delta_x, "y": scroll_delta_y},
                )

            element_ids = self._element_ids.copy()
            # Fast path for scroll-only refreshes on the same page: reuse discovered
            # locators and only re-measure live bounding boxes + capture screenshot.
            can_reuse = (
                bool(scroll_delta_x or scroll_delta_y)
                and bool(self._discovered_elements)
                and bool(self._last_view)
                and self._last_view.get("url") == page.url
            )
            if can_reuse:
                discovered_elements = self._discovered_elements
            else:
                discovered_elements = await discover_elements(page, element_ids)
            result = await capture_preview(page, discovered_elements)
            if self._last_view and self._last_view["url"] == result["url"]:
                seen = {item["element_id"] for item in result["elements"]}
                result["elements"].extend(
                    {**item, "bounding_box": None, "observed_in_previous_view": True}
                    for item in self._last_view["elements"]
                    if item["element_id"] not in seen and item.get("locator_strategy")
                )
            self._last_view = result
            self._element_ids = element_ids
            self._discovered_elements = discovered_elements
            return result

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
                self._context = None
                self._playwright = None
                self._active_inspection_id = None
                self._element_ids.clear()
                self._discovered_elements.clear()
                self._last_view = None
