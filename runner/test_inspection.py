import base64
import os
import struct
import unittest

from runner.inspection import capture_preview, discover_elements, read_viewport_state
from runner.main import InspectionRunner


TEST_URL = os.environ.get("INSPECTION_TEST_URL")


@unittest.skipUnless(TEST_URL, "INSPECTION_TEST_URL must point to a real running page.")
class InspectionRunnerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.runner = InspectionRunner()

    async def asyncTearDown(self):
        await self.runner.close()

    def assert_preview_dimensions_match(self, result):
        preview = result["preview"]
        screenshot = base64.b64decode(preview["image_base64"], validate=True)
        self.assertEqual(screenshot[:8], b"\x89PNG\r\n\x1a\n")

        image_width, image_height = struct.unpack(">II", screenshot[16:24])
        self.assertEqual(image_width, preview["viewport_width"])
        self.assertEqual(image_height, preview["viewport_height"])

    async def test_real_inspection_returns_verified_elements_and_png(self):
        result = await self.runner.inspect(TEST_URL)

        self.assert_preview_dimensions_match(result)
        self.assertTrue(result["elements"])
        element_ids = [element["element_id"] for element in result["elements"]]
        self.assertEqual(len(element_ids), len(set(element_ids)))

        for element in result["elements"]:
            self.assertTrue(element["locator"])
            self.assertEqual(element["match_count"], 1)
            box = element["bounding_box"]

            if box is not None:
                self.assertEqual(set(box), {"x", "y", "width", "height"})
                self.assertGreaterEqual(box["width"], 0)
                self.assertGreaterEqual(box["height"], 0)

    async def test_repeated_inspections_reuse_the_visible_page(self):
        await self.runner.inspect(TEST_URL)
        first_page = self.runner.page
        first_browser = first_page.context.browser

        result = await self.runner.inspect(TEST_URL)

        self.assertIs(self.runner.page, first_page)
        self.assertIs(self.runner.page.context.browser, first_browser)
        self.assert_preview_dimensions_match(result)

    async def test_offscreen_and_missing_boxes_preserve_element_ids_and_scroll(self):
        await self.runner.inspect(TEST_URL)
        page = self.runner.page
        await page.set_viewport_size({"width": 1280, "height": 240})
        await page.evaluate("() => window.scrollTo(0, document.documentElement.scrollHeight)")

        discovered = await discover_elements(page)
        original_ids = [element.record["element_id"] for element in discovered]
        original_locators = [element.record["locator"] for element in discovered]
        initial_viewport = await read_viewport_state(page)
        result = await capture_preview(page, discovered)
        final_viewport = await read_viewport_state(page)

        self.assertEqual(initial_viewport, final_viewport)
        self.assertEqual(original_ids, [element["element_id"] for element in result["elements"]])
        self.assertEqual(original_locators, [element["locator"] for element in result["elements"]])
        self.assert_preview_dimensions_match(result)
        self.assertTrue(any(element["bounding_box"] is None for element in result["elements"]))

        viewport_height = result["preview"]["viewport_height"]
        offscreen_boxes = [
            element["bounding_box"]
            for element in result["elements"]
            if element["bounding_box"] is not None
            and (
                element["bounding_box"]["y"] >= viewport_height
                or element["bounding_box"]["y"] + element["bounding_box"]["height"] <= 0
            )
        ]
        self.assertTrue(offscreen_boxes)

        for element, captured in zip(discovered, result["elements"], strict=True):
            if captured["bounding_box"] is not None:
                current_box = await element.locator.bounding_box()
                self.assertIsNotNone(current_box)

                for coordinate in ("x", "y", "width", "height"):
                    self.assertAlmostEqual(
                        captured["bounding_box"][coordinate],
                        current_box[coordinate],
                        places=2,
                    )

    async def test_css_pixel_capture_can_reuse_an_existing_hidpi_page(self):
        await self.runner.inspect(TEST_URL)
        browser = self.runner.page.context.browser
        existing_page = await browser.new_page(
            viewport={"width": 1280, "height": 720},
            device_scale_factor=2,
        )
        borrowed_runner = InspectionRunner(existing_page)

        try:
            result = await borrowed_runner.inspect(TEST_URL)
            self.assertIs(borrowed_runner.page, existing_page)
            self.assertAlmostEqual(
                await existing_page.evaluate("window.devicePixelRatio"),
                2,
                places=5,
            )
            self.assert_preview_dimensions_match(result)
            await borrowed_runner.close()
            self.assertFalse(existing_page.is_closed())
        finally:
            await borrowed_runner.close()
            await existing_page.close()


if __name__ == "__main__":
    unittest.main()
