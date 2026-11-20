import base64
import os
import struct
import unittest

from runner.inspection import capture_preview, discover_elements, read_viewport_state
from runner.main import InspectionRunner, PreviewUnavailableError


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

    async def test_text_only_button_and_dynamic_dialog_are_reinspectable(self):
        await self.runner.inspect(TEST_URL, "dialog")
        page = self.runner.page
        await page.set_content("""<!doctype html>
            <button onclick="this.remove(); document.querySelector('dialog').showModal()">
                Open preferences
            </button>
            <dialog><label>Display name <input></label><button>Save</button></dialog>
        """)
        await page.evaluate("sessionStorage.setItem('capture-session', 'preserved')")
        first_view = await self.runner.refresh_preview("dialog")
        trigger = next(item for item in first_view["elements"] if "Open preferences" in item["label"])
        self.assertEqual(trigger["locator_strategy"], {
            "kind": "role", "role": "button", "name": "Open preferences",
        })
        await page.get_by_role("button", name="Open preferences").click()
        await page.get_by_role("textbox", name="Display name").fill("Do not capture this input")
        second_view = await self.runner.refresh_preview("dialog")
        field = next(item for item in second_view["elements"] if "Display name" in item["label"])
        previous_trigger = next(item for item in second_view["elements"] if item["element_id"] == trigger["element_id"])
        self.assertTrue(previous_trigger["observed_in_previous_view"])
        self.assertIsNone(previous_trigger["bounding_box"])
        self.assertIsNotNone(field["bounding_box"])
        self.assertIsNotNone(field["locator_strategy"])
        self.assertNotIn("Do not capture this input", field["label"])
        self.assertEqual(await page.evaluate("sessionStorage.getItem('capture-session')"), "preserved")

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

    async def test_refresh_captures_manual_view_changes_without_navigation(self):
        await self.runner.inspect(TEST_URL, "current-view")
        page = self.runner.page
        navigation_time = await page.evaluate("performance.timeOrigin")
        await page.get_by_label("Page URL", exact=True).fill(TEST_URL)
        await page.set_viewport_size({"width": 390, "height": 240})
        await page.evaluate("window.scrollTo({top: 160, behavior: 'instant'})")
        viewport = await read_viewport_state(page)

        result = await self.runner.refresh_preview("current-view")

        self.assertIs(self.runner.page, page)
        self.assertEqual(await page.evaluate("performance.timeOrigin"), navigation_time)
        self.assertEqual(await page.get_by_label("Page URL", exact=True).input_value(), TEST_URL)
        self.assertGreater(result["preview"]["scroll_y"], 0)
        for field in ("scroll_x", "scroll_y", "page_width", "page_height"):
            self.assertEqual(result["preview"][field], viewport[field])
        self.assert_preview_dimensions_match(result)

    async def test_scroll_refresh_updates_boxes_and_retains_element_ids(self):
        await self.runner.inspect(TEST_URL, "scroll-view")
        page = self.runner.page
        await page.set_viewport_size({"width": 1280, "height": 240})
        original = await self.runner.refresh_preview("scroll-view")
        refreshed = await self.runner.refresh_preview("scroll-view", scroll_delta_y=180)

        self.assertGreater(refreshed["preview"]["scroll_y"], original["preview"]["scroll_y"])
        self.assertNotEqual(
            original["preview"]["image_base64"], refreshed["preview"]["image_base64"],
        )
        original_ids = {element["locator"]: element["element_id"] for element in original["elements"]}
        for element in refreshed["elements"]:
            self.assertEqual(element["element_id"], original_ids[element["locator"]])

        discovered = await discover_elements(page)
        refreshed_boxes = {element["locator"]: element["bounding_box"] for element in refreshed["elements"]}
        for element in discovered:
            actual_box = await element.locator.bounding_box()
            captured_box = refreshed_boxes[element.record["locator"]]
            if actual_box is None:
                self.assertIsNone(captured_box)
            else:
                for coordinate in actual_box:
                    self.assertAlmostEqual(actual_box[coordinate], captured_box[coordinate], places=2)

        top = await self.runner.refresh_preview("scroll-view", scroll_delta_y=-10_000)
        self.assertEqual(top["preview"]["scroll_y"], 0)
        self.assert_preview_dimensions_match(refreshed)

    async def test_replaced_or_closed_pages_cannot_be_refreshed(self):
        await self.runner.inspect(TEST_URL, "first-view")
        await self.runner.inspect(TEST_URL, "second-view")
        with self.assertRaises(PreviewUnavailableError):
            await self.runner.refresh_preview("first-view", scroll_delta_y=100)

        await self.runner.refresh_preview("second-view")
        await self.runner.page.close()
        with self.assertRaises(PreviewUnavailableError):
            await self.runner.refresh_preview("second-view")

    async def test_refresh_rediscovers_changed_controls_without_reassigning_ids(self):
        original = await self.runner.inspect(TEST_URL, "changing-view")
        original_ids = {element["locator"]: element["element_id"] for element in original["elements"]}
        await self.runner.page.get_by_role("button", name="Overview", exact=True).click()
        overview = await self.runner.refresh_preview("changing-view")
        self.assertNotEqual(original["preview"]["image_base64"], overview["preview"]["image_base64"])

        added_elements = [element for element in overview["elements"] if element["locator"] not in original_ids]
        self.assertTrue(added_elements)
        original_id_values = set(original_ids.values())
        for element in added_elements:
            self.assertNotIn(element["element_id"], original_id_values)
        for element in overview["elements"]:
            if element["locator"] in original_ids:
                self.assertEqual(element["element_id"], original_ids[element["locator"]])

        await self.runner.page.get_by_role("button", name="Inspect a page", exact=True).click()
        restored = await self.runner.refresh_preview("changing-view")
        self.assertEqual(
            original_ids,
            {element["locator"]: element["element_id"] for element in restored["elements"]
             if not element.get("observed_in_previous_view")},
        )


if __name__ == "__main__":
    unittest.main()
