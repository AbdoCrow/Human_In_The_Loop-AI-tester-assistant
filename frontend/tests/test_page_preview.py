import os
import unittest
from urllib.parse import urlsplit

from playwright.async_api import expect

from runner.main import InspectionRunner


FRONTEND_URL = os.environ.get("INSPECTION_TEST_URL", "").rstrip("/")


def visible_box(element, preview):
    box = element["bounding_box"]

    if box is None:
        return None

    left = max(0, box["x"])
    top = max(0, box["y"])
    right = min(preview["viewport_width"], box["x"] + box["width"])
    bottom = min(preview["viewport_height"], box["y"] + box["height"])

    if right <= left or bottom <= top:
        return None

    return {"x": left, "y": top, "width": right - left, "height": bottom - top}


@unittest.skipUnless(
    FRONTEND_URL,
    "INSPECTION_TEST_URL must point to the running frontend with its real API.",
)
class PagePreviewTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.browser = InspectionRunner()
        await self.browser.inspect(FRONTEND_URL)
        self.page = self.browser.page
        self.page.set_default_timeout(10_000)
        self.dropdown = self.page.get_by_role("combobox", name="Element", exact=True)
        self.image = self.page.get_by_role("img", name="Inspected page screenshot")

    async def asyncTearDown(self):
        await self.browser.close()

    async def inspect_from_ui(self, url=FRONTEND_URL):
        await self.page.get_by_label("Page URL", exact=True).fill(url)

        async with self.page.expect_response(
            lambda response: response.request.method == "POST"
            and urlsplit(response.url).path == "/inspections",
            timeout=60_000,
        ) as pending:
            await self.page.get_by_role("main").get_by_role(
                "button", name="Inspect page", exact=True,
            ).click()

        response = await pending.value
        body = await response.json()
        self.assertEqual(response.status, 201)
        await expect(self.image).to_be_visible()
        await expect(self.dropdown).to_be_enabled()
        await expect(self.image).to_have_js_property("complete", True)
        self.assertEqual(
            await self.image.evaluate("image => image.naturalWidth"),
            body["preview"]["viewport_width"],
        )
        self.assertTrue(
            (await self.image.get_attribute("src")).endswith(body["preview"]["image_base64"]),
        )
        return body, response.request.post_data_json["session_id"]

    def visible_elements(self, inspection):
        return [
            element for element in inspection["elements"]
            if visible_box(element, inspection["preview"]) is not None
        ]

    def highlight(self, element):
        return self.page.get_by_role(
            "button",
            name=f"Select {element['element_id']}: {element['label']}",
            exact=True,
        )

    async def assert_locator_details(self, element):
        details = self.page.get_by_role("region", name="Locator details")
        await expect(details).to_be_visible()
        await expect(details.get_by_text(element["locator"], exact=True)).to_be_visible()

    async def test_box_dropdown_and_keyboard_share_multiple_selections(self):
        inspection, session_id = await self.inspect_from_ui()
        first, second = self.visible_elements(inspection)[:2]

        await self.highlight(first).click()
        await expect(self.dropdown).to_have_value(first["element_id"])
        await expect(self.highlight(first)).to_have_attribute("aria-pressed", "true")
        await self.assert_locator_details(first)

        await self.dropdown.select_option(second["element_id"])
        await expect(self.highlight(second)).to_have_attribute("aria-pressed", "true")
        await expect(self.highlight(first)).to_have_attribute("aria-pressed", "true")
        await self.assert_locator_details(second)
        selected_list = self.page.get_by_role("list", name="Selected elements", exact=True)
        await expect(selected_list.get_by_role("listitem")).to_have_count(2)
        await expect(self.page.locator(".selection-summary")).to_contain_text("2 elements selected")

        search = self.page.get_by_role("searchbox", name="Search observed elements")
        await search.fill(second["locator"])
        await self.dropdown.select_option(first["element_id"])
        await expect(self.dropdown).to_have_value(first["element_id"])
        await self.assert_locator_details(first)
        await expect(selected_list.get_by_role("listitem")).to_have_count(2)
        await search.clear()

        await self.highlight(first).focus()
        await self.page.keyboard.press("Enter")
        await expect(self.highlight(first)).to_have_attribute("aria-pressed", "false")
        await expect(self.dropdown).to_have_value(second["element_id"])
        await expect(selected_list.get_by_role("listitem")).to_have_count(1)
        await self.page.keyboard.press("Space")
        await expect(self.dropdown).to_have_value(first["element_id"])
        await expect(self.highlight(first)).to_have_attribute("aria-pressed", "true")
        await self.highlight(second).click()
        await expect(self.dropdown).to_have_value(first["element_id"])
        await expect(self.highlight(second)).to_have_attribute("aria-pressed", "false")

        await self.page.get_by_role(
            "button", name=f"Remove {first['element_id']}: {first['label']}", exact=True,
        ).click()
        await expect(self.dropdown).to_have_value("")
        await expect(selected_list).to_have_count(0)
        await self.dropdown.select_option(first["element_id"])
        await self.dropdown.select_option(second["element_id"])
        await self.dropdown.select_option(first["element_id"])
        await expect(selected_list.get_by_role("listitem")).to_have_count(2)
        await self.page.get_by_role(
            "button", name=f"View {second['element_id']}: {second['label']}", exact=True,
        ).click()
        await self.assert_locator_details(second)
        await expect(selected_list.get_by_role("listitem")).to_have_count(2)

        self.assertEqual(len(self.page.frames), 1)
        self.assertEqual(
            await self.page.locator(".preview-viewport input, .preview-viewport select, .preview-viewport a").count(),
            0,
        )
        session_response = await self.page.request.get(f"{FRONTEND_URL}/sessions/{session_id}")
        self.assertEqual(len((await session_response.json())["inspections"]), 1)

        await self.page.get_by_role("button", name="Clear selection", exact=True).click()
        await expect(self.dropdown).to_have_value("")
        self.assertEqual(await self.page.locator('.preview-highlight[aria-pressed="true"]').count(), 0)
        await expect(self.page.get_by_role("region", name="Locator details")).to_have_count(0)

    async def test_null_and_offscreen_boxes_remain_selectable(self):
        inspection, _ = await self.inspect_from_ui()
        missing_box = next(
            element for element in inspection["elements"]
            if element["bounding_box"] is None
        )
        offscreen = next(
            element for element in inspection["elements"]
            if element["bounding_box"] is not None
            and visible_box(element, inspection["preview"]) is None
        )

        for element in (missing_box, offscreen):
            await self.dropdown.select_option(element["element_id"])
            await expect(self.dropdown).to_have_value(element["element_id"])
            await self.assert_locator_details(element)
            self.assertEqual(await self.highlight(element).count(), 0)

        await expect(self.page.get_by_text("Outside the captured viewport.", exact=True)).to_be_visible()
        await expect(
            self.page.get_by_role("list", name="Selected elements").get_by_role("listitem"),
        ).to_have_count(2)

    async def test_resizing_keeps_boxes_aligned_with_the_real_image(self):
        inspection, _ = await self.inspect_from_ui()
        element = self.visible_elements(inspection)[0]
        box = visible_box(element, inspection["preview"])
        preview = inspection["preview"]
        await self.dropdown.select_option(element["element_id"])

        for width, height in ((1440, 1000), (1024, 900), (768, 900), (390, 844)):
            await self.page.set_viewport_size({"width": width, "height": height})
            await expect(self.image).to_be_visible()
            image_bounds = await self.image.bounding_box()
            highlight_bounds = await self.highlight(element).bounding_box()
            scale_x = image_bounds["width"] / preview["viewport_width"]
            scale_y = image_bounds["height"] / preview["viewport_height"]

            self.assertAlmostEqual(
                image_bounds["width"] / image_bounds["height"],
                preview["viewport_width"] / preview["viewport_height"],
                places=2,
            )
            expected_bounds = {
                "x": image_bounds["x"] + box["x"] * scale_x,
                "y": image_bounds["y"] + box["y"] * scale_y,
                "width": box["width"] * scale_x,
                "height": box["height"] * scale_y,
            }

            for coordinate in expected_bounds:
                self.assertAlmostEqual(
                    highlight_bounds[coordinate], expected_bounds[coordinate], delta=1,
                )

            self.assertLessEqual(
                await self.page.evaluate("document.documentElement.scrollWidth"),
                width + 1,
            )
            await expect(self.dropdown).to_have_value(element["element_id"])

    async def test_new_inspection_replaces_data_and_resets_selection(self):
        first, session_id = await self.inspect_from_ui()
        for selected in self.visible_elements(first)[:2]:
            await self.dropdown.select_option(selected["element_id"])

        second, second_session_id = await self.inspect_from_ui()

        self.assertEqual(session_id, second_session_id)
        self.assertNotEqual(first["inspection_id"], second["inspection_id"])
        await expect(self.dropdown).to_have_value("")
        self.assertEqual(await self.page.locator('.preview-highlight[aria-pressed="true"]').count(), 0)
        self.assertEqual(
            await self.dropdown.locator("option").count(),
            len(second["elements"]) + 1,
        )
        await expect(self.page.get_by_role("region", name="Locator details")).to_have_count(0)
        await expect(self.page.get_by_role("list", name="Selected elements")).to_have_count(0)

    async def test_failed_inspection_keeps_the_previous_preview_and_selection(self):
        inspection, _ = await self.inspect_from_ui()
        selected_elements = self.visible_elements(inspection)[:2]
        for selected in selected_elements:
            await self.dropdown.select_option(selected["element_id"])
        original_image = await self.image.get_attribute("src")

        await self.page.get_by_label("Page URL", exact=True).fill("http://127.0.0.1:0/")
        async with self.page.expect_response(
            lambda response: response.request.method == "POST"
            and urlsplit(response.url).path == "/inspections",
        ) as pending:
            await self.page.get_by_role("main").get_by_role(
                "button", name="Inspect page", exact=True,
            ).click()

        response = await pending.value
        self.assertEqual(response.status, 502)
        detail = (await response.json())["detail"]
        await expect(self.page.get_by_role("alert")).to_contain_text(detail)
        self.assertTrue(await self.image.get_attribute("src") == original_image)
        await expect(self.dropdown).to_have_value(selected["element_id"])
        for selected in selected_elements:
            await expect(self.highlight(selected)).to_have_attribute("aria-pressed", "true")
        await expect(
            self.page.get_by_role("list", name="Selected elements").get_by_role("listitem"),
        ).to_have_count(2)

    async def test_goal_removal_keeps_the_other_selection(self):
        inspection, _ = await self.inspect_from_ui()
        first, second = self.visible_elements(inspection)[:2]
        await self.highlight(first).click()
        await self.dropdown.select_option(second["element_id"])
        await self.page.get_by_role("button", name="Set testing goal", exact=True).click()
        goal_selection = self.page.get_by_role("region", name="Selected elements", exact=True)
        await expect(goal_selection.get_by_role("checkbox")).to_have_count(2)
        first_row = goal_selection.get_by_role("listitem").filter(
            has=self.page.get_by_text(first["element_id"], exact=True),
        )
        await first_row.get_by_role("checkbox").click()
        await expect(goal_selection.get_by_role("checkbox")).to_have_count(1)
        await expect(goal_selection.get_by_text(second["element_id"], exact=True)).to_be_visible()

        await self.page.get_by_role("button", name="Back to inspection", exact=True).click()
        await expect(self.dropdown).to_have_value(second["element_id"])
        await expect(self.highlight(first)).to_have_attribute("aria-pressed", "false")
        await expect(self.highlight(second)).to_have_attribute("aria-pressed", "true")

    async def test_scroll_controls_and_wheel_update_the_real_preview(self):
        inspection, session_id = await self.inspect_from_ui()
        first, second = self.visible_elements(inspection)[:2]
        await self.dropdown.select_option(first["element_id"])
        await self.dropdown.select_option(second["element_id"])
        endpoint = f"/inspections/{inspection['inspection_id']}/preview"

        async with self.page.expect_response(
            lambda response: urlsplit(response.url).path == endpoint
            and response.request.post_data_json["scroll_delta_y"] > 0,
        ) as pending:
            await self.page.get_by_role("button", name="Scroll down", exact=True).click()
        response = await pending.value
        self.assertEqual(response.status, 200)
        scrolled = await response.json()
        self.assertGreater(scrolled["preview"]["scroll_y"], inspection["preview"]["scroll_y"])
        await expect(self.page.get_by_role("button", name="Scroll up", exact=True)).to_be_enabled()
        await expect(self.dropdown).to_have_value(second["element_id"])

        async with self.page.expect_response(
            lambda response: urlsplit(response.url).path == endpoint
            and response.request.post_data_json["scroll_delta_y"] == 0,
        ) as pending:
            await self.page.get_by_role("button", name="Refresh", exact=True).click()
        refreshed = await (await pending.value).json()
        self.assertEqual(refreshed["inspection_id"], inspection["inspection_id"])
        self.assertEqual(refreshed["preview"]["scroll_y"], scrolled["preview"]["scroll_y"])

        await self.image.hover()
        workspace_scroll = await self.page.evaluate("window.scrollY")
        async with self.page.expect_response(
            lambda response: urlsplit(response.url).path == endpoint
            and response.request.post_data_json["scroll_delta_y"] < 0,
        ) as pending:
            await self.page.mouse.wheel(0, -240)
        wheeled = await (await pending.value).json()
        self.assertLess(wheeled["preview"]["scroll_y"], scrolled["preview"]["scroll_y"])
        self.assertEqual(await self.page.evaluate("window.scrollY"), workspace_scroll)
        await expect(self.dropdown).to_have_value(second["element_id"])
        await expect(
            self.page.get_by_role("list", name="Selected elements").get_by_role("listitem"),
        ).to_have_count(2)
        session_response = await self.page.request.get(f"{FRONTEND_URL}/sessions/{session_id}")
        self.assertEqual(len((await session_response.json())["inspections"]), 1)

    async def test_automatic_updates_capture_changes_to_the_open_page(self):
        inspection, session_id = await self.inspect_from_ui()
        first, second = self.visible_elements(inspection)[:2]
        await self.dropdown.select_option(first["element_id"])
        await self.dropdown.select_option(second["element_id"])
        search = self.page.get_by_role("searchbox", name="Search observed elements")
        await search.fill(second["locator"])
        await self.dropdown.focus()
        endpoint = f"/inspections/{inspection['inspection_id']}/preview"

        # Move the real Chromium page outside the UI, then wait for its automatic capture.
        changed_response = await self.page.request.post(
            f"{FRONTEND_URL}{endpoint}",
            data={"session_id": session_id, "scroll_delta_y": 120},
        )
        self.assertEqual(changed_response.status, 200)
        changed = await changed_response.json()
        self.assertGreater(changed["preview"]["scroll_y"], inspection["preview"]["scroll_y"])
        async with self.page.expect_response(
            lambda response: urlsplit(response.url).path == endpoint
            and response.request.post_data_json["scroll_delta_y"] == 0,
        ) as pending:
            response = await pending.value
        self.assertEqual(response.status, 200)
        updated = await response.json()
        self.assertEqual(updated["preview"]["scroll_y"], changed["preview"]["scroll_y"])
        await self.page.wait_for_function(
            "expected => document.querySelector('.preview-image')?.src.endsWith(expected)",
            arg=updated["preview"]["image_base64"],
        )
        await expect(self.dropdown).to_be_focused()
        await expect(self.dropdown).to_have_value(second["element_id"])
        await expect(search).to_have_value(second["locator"])
        await expect(
            self.page.get_by_role("list", name="Selected elements").get_by_role("listitem"),
        ).to_have_count(2)
        await self.assert_locator_details(second)

    async def test_assistant_saves_current_scope_and_displays_locator_errors(self):
        inspection, session_id = await self.inspect_from_ui()
        selected = next(element for element in inspection["elements"] if not element["reusable_locator"])
        await self.dropdown.select_option(selected["element_id"])
        await self.page.get_by_role("button", name="Set testing goal", exact=True).click()
        goal = "Verify the selected element is visible on initial load."
        await self.page.get_by_label("Testing goal", exact=True).fill(goal)

        async with self.page.expect_response(
            lambda response: response.request.method == "POST"
            and urlsplit(response.url).path == f"/sessions/{session_id}/assistant",
        ) as pending:
            await self.page.get_by_role("button", name="Analyze selection", exact=True).click()

        response = await pending.value
        self.assertEqual(response.status, 422)
        self.assertEqual(response.request.post_data_json, {})
        detail = (await response.json())["detail"]
        self.assertEqual(detail["error"], "INVALID_LOCATORS")
        await expect(self.page.locator(".assistant-error")).to_contain_text(detail["message"])
        await expect(self.page.locator(".assistant-error")).to_contain_text(selected["label"])
        self.assertEqual(await self.page.locator(".message-assistant, .assistant-usage").count(), 0)

        session = await self.page.request.get(f"{FRONTEND_URL}/sessions/{session_id}")
        saved = await session.json()
        self.assertEqual(saved["inspection_id"], inspection["inspection_id"])
        self.assertEqual(saved["selected_element_ids"], [selected["element_id"]])
        self.assertEqual(saved["testing_goal"], goal)

    @unittest.skipUnless(
        os.environ.get("INSPECTION_TEST_ASSISTANT") == "1",
        "Set INSPECTION_TEST_ASSISTANT=1 to exercise a real configured Ollama model.",
    )
    async def test_assistant_displays_a_real_model_reply_and_usage(self):
        inspection, session_id = await self.inspect_from_ui()
        selected = next(element for element in inspection["elements"] if element["reusable_locator"] == "#page-url")
        await self.dropdown.select_option(selected["element_id"])
        await self.page.get_by_role("button", name="Set testing goal", exact=True).click()
        await self.page.get_by_label("Testing goal", exact=True).fill(
            "Test filling the selected Page URL field. If I have not supplied the exact text to enter "
            "and the expected value, ask for those details before generating a test."
        )

        def is_assistant_reply(response):
            return (response.request.method == "POST"
                    and urlsplit(response.url).path == f"/sessions/{session_id}/assistant")

        async with self.page.expect_response(
            is_assistant_reply, timeout=210_000,
        ) as pending:
            await self.page.get_by_role("button", name="Analyze selection", exact=True).click()
            await expect(self.page.get_by_text("Waiting for assistant…", exact=True).last).to_be_visible()

        response = await pending.value
        clarification = await response.json()
        self.assertEqual(response.status, 200, str(clarification))
        self.assertEqual(clarification["status"], "CLARIFICATION_REQUIRED", str(clarification))
        await expect(self.page.get_by_label("Clarification requested")).to_contain_text(clarification["content"])
        answer = f"Enter {FRONTEND_URL}/ in the textbox and verify its value exactly equals that same URL."
        await self.page.get_by_label("Reply to assistant", exact=True).fill(answer)
        async with self.page.expect_response(is_assistant_reply, timeout=210_000) as pending:
            await self.page.get_by_role("button", name="Send", exact=True).click()

        response = await pending.value
        requirements = response.request.post_data_json["additional_requirements"]
        self.assertIn(clarification["content"], requirements)
        self.assertIn(answer, requirements)
        reply = await response.json()
        self.assertEqual(response.status, 200, str(reply))
        self.assertTrue(reply["model"])
        self.assertGreater(reply["total_tokens"], 0)
        self.assertGreater(reply["response_time_seconds"], 0)
        message = self.page.locator(".message-assistant").last
        await expect(self.page.locator(".message-assistant")).to_have_count(2)
        if reply["status"] == "CLARIFICATION_REQUIRED":
            await expect(message.get_by_text(reply["content"], exact=True)).to_be_visible()
            await expect(self.page.get_by_label("Reply to assistant", exact=True)).to_be_enabled()
        else:
            self.assertIn(reply["status"], ("CODE_GENERATED", "CODE_REVIEW_REQUIRED"))
            if reply["content"]:
                await expect(message.locator("pre code")).to_have_text(reply["content"])
            for error in reply["validation_errors"]:
                await expect(message.get_by_text(error, exact=True)).to_be_visible()
        await expect(self.page.locator(".assistant-usage")).to_contain_text(reply["model"])
        await expect(self.page.locator(".assistant-error")).to_have_count(0)
        print(f"\n{reply['status']}: {reply['model']}, {reply['total_tokens']} tokens, {reply['response_time_seconds']} s")


if __name__ == "__main__":
    unittest.main()
