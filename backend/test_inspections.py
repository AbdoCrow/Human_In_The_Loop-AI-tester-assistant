import base64
import json
import os
import struct
import unittest
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

from backend.app.main import app, lifespan


API_URL = os.environ.get("INSPECTION_API_URL", "").rstrip("/")
PAGE_URL = os.environ.get("INSPECTION_TEST_URL", "")


def request_api(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json"}

    if data is not None:
        headers["Content-Type"] = "application/json"

    request = Request(f"{API_URL}{path}", data=data, headers=headers, method=method)

    try:
        response = urlopen(request, timeout=60)
    except HTTPError as error:
        response = error

    with response:
        return response.status, json.load(response)


@unittest.skipUnless(
    API_URL and PAGE_URL,
    "INSPECTION_API_URL and INSPECTION_TEST_URL must point to running services.",
)
class InspectionApiTests(unittest.TestCase):
    def setUp(self):
        status, session = request_api("POST", "/sessions")
        self.assertEqual(status, 201)
        self.session_id = session["session_id"]

    def inspect_page(self):
        status, inspection = request_api(
            "POST",
            "/inspections",
            {"session_id": self.session_id, "url": PAGE_URL},
        )
        self.assertEqual(status, 201, inspection)
        return inspection

    def get_session(self):
        status, session = request_api("GET", f"/sessions/{self.session_id}")
        self.assertEqual(status, 200)
        return session

    def test_new_session_contains_no_inspections_or_assistant_data(self):
        session = self.get_session()

        self.assertEqual(session["session_id"], self.session_id)
        self.assertEqual(session["inspections"], [])
        self.assertEqual(session["selected_element_ids"], [])
        self.assertIsNone(session["inspection_id"])
        self.assertIsNone(session["testing_goal"])
        self.assertEqual(session["assistant_messages"], [])

    def test_real_inspection_returns_and_saves_matching_preview_and_elements(self):
        inspection = self.inspect_page()
        preview = inspection["preview"]
        screenshot = base64.b64decode(preview["image_base64"], validate=True)

        self.assertEqual(screenshot[:8], b"\x89PNG\r\n\x1a\n")
        image_width, image_height = struct.unpack(">II", screenshot[16:24])
        self.assertEqual(image_width, preview["viewport_width"])
        self.assertEqual(image_height, preview["viewport_height"])
        self.assertTrue(inspection["elements"])

        element_ids = [element["element_id"] for element in inspection["elements"]]
        self.assertEqual(len(element_ids), len(set(element_ids)))
        self.assertTrue(any(element["bounding_box"] is None for element in inspection["elements"]))

        for element in inspection["elements"]:
            self.assertTrue(element["locator"])
            self.assertEqual(element["match_count"], 1)
            box = element["bounding_box"]

            if box is not None:
                self.assertEqual(set(box), {"x", "y", "width", "height"})
                self.assertGreaterEqual(box["width"], 0)
                self.assertGreaterEqual(box["height"], 0)

        session = self.get_session()
        self.assertEqual(session["inspection_id"], inspection["inspection_id"])
        self.assertTrue(
            session["inspections"][0] == inspection,
            "Saved inspection must retain the exact preview, IDs, and locator fields.",
        )

    def test_second_inspection_updates_active_capture_and_keeps_history(self):
        first = self.inspect_page()
        second = self.inspect_page()
        session = self.get_session()

        self.assertNotEqual(first["inspection_id"], second["inspection_id"])
        self.assertEqual(session["inspection_id"], second["inspection_id"])
        self.assertEqual(session["selected_element_ids"], [])
        self.assertEqual(len(session["inspections"]), 2)
        self.assertTrue(session["inspections"][0] == second)
        self.assertTrue(session["inspections"][1] == first)

    def test_invalid_url_is_rejected_without_creating_an_inspection(self):
        status, error = request_api(
            "POST",
            "/inspections",
            {"session_id": self.session_id, "url": "not a URL"},
        )

        self.assertEqual(status, 422)
        self.assertTrue(error["detail"])
        self.assertEqual(self.get_session()["inspections"], [])

    def test_missing_session_returns_404(self):
        missing_id = uuid4().hex
        status, error = request_api("GET", f"/sessions/{missing_id}")
        self.assertEqual(status, 404)
        self.assertEqual(error["detail"], "Session not found.")

        status, error = request_api(
            "POST",
            "/inspections",
            {"session_id": missing_id, "url": PAGE_URL},
        )
        self.assertEqual(status, 404)
        self.assertEqual(error["detail"], "Session not found.")

    def test_failed_navigation_preserves_the_previous_capture(self):
        original = self.inspect_page()
        status, error = request_api(
            "POST",
            "/inspections",
            {"session_id": self.session_id, "url": "http://127.0.0.1:0/"},
        )

        self.assertEqual(status, 502)
        self.assertTrue(error["detail"])
        self.assertIn("net::ERR_UNSAFE_PORT", error["detail"])
        session = self.get_session()
        self.assertEqual(session["inspection_id"], original["inspection_id"])
        self.assertEqual(len(session["inspections"]), 1)
        self.assertTrue(session["inspections"][0] == original)

        recovered = self.inspect_page()
        self.assertTrue(self.get_session()["inspections"] == [recovered, original])

    def test_frontend_origin_can_send_json_inspection_requests(self):
        frontend_url = urlsplit(PAGE_URL)
        origin = f"{frontend_url.scheme}://{frontend_url.netloc}"
        request = Request(
            f"{API_URL}/inspections",
            method="OPTIONS",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )

        with urlopen(request, timeout=10) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers["Access-Control-Allow-Origin"], origin)
            self.assertIn("POST", response.headers["Access-Control-Allow-Methods"])

    def test_scroll_and_refresh_replace_the_current_capture_without_extra_history(self):
        original = self.inspect_page()
        endpoint = f"/inspections/{original['inspection_id']}/preview"
        status, scrolled = request_api(
            "POST", endpoint,
            {"session_id": self.session_id, "scroll_delta_y": 240},
        )

        self.assertEqual(status, 200)
        self.assertEqual(scrolled["inspection_id"], original["inspection_id"])
        self.assertGreater(scrolled["preview"]["scroll_y"], original["preview"]["scroll_y"])
        self.assertGreaterEqual(scrolled["preview"]["page_height"], scrolled["preview"]["viewport_height"])
        self.assertEqual(
            {element["locator"]: element["element_id"] for element in original["elements"]},
            {element["locator"]: element["element_id"] for element in scrolled["elements"]},
        )

        status, refreshed = request_api("POST", endpoint, {"session_id": self.session_id})
        self.assertEqual(status, 200)
        self.assertEqual(refreshed["preview"]["scroll_y"], scrolled["preview"]["scroll_y"])
        self.assertTrue(self.get_session()["inspections"] == [refreshed])

    def test_preview_requests_require_the_owning_session_and_open_inspection(self):
        original = self.inspect_page()
        endpoint = f"/inspections/{original['inspection_id']}/preview"
        status, other_session = request_api("POST", "/sessions")
        self.assertEqual(status, 201)
        status, error = request_api("POST", endpoint, {"session_id": other_session["session_id"]})
        self.assertEqual(status, 404)
        self.assertEqual(error["detail"], "Inspection not found in this session.")

        status, error = request_api("POST", endpoint, {"session_id": uuid4().hex})
        self.assertEqual(status, 404)
        self.assertEqual(error["detail"], "Session not found.")

        current = self.inspect_page()
        status, error = request_api("POST", endpoint, {"session_id": self.session_id})
        self.assertEqual(status, 409)
        self.assertIn("no longer open", error["detail"])
        self.assertTrue(self.get_session()["inspections"] == [current, original])

    def test_invalid_scroll_is_rejected_without_replacing_the_capture(self):
        original = self.inspect_page()
        status, error = request_api(
            "POST", f"/inspections/{original['inspection_id']}/preview",
            {"session_id": self.session_id, "scroll_delta_y": "not-a-number"},
        )
        self.assertEqual(status, 422)
        self.assertTrue(error["detail"])
        self.assertTrue(self.get_session()["inspections"] == [original])


@unittest.skipUnless(PAGE_URL, "INSPECTION_TEST_URL must point to a running frontend.")
class BrowserLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_shutdown_closes_the_owned_browser(self):
        async with lifespan(app):
            runner = app.state.inspection_runner
            await runner.inspect(PAGE_URL)
            captured_page = runner.page
            self.assertFalse(captured_page.is_closed())

        self.assertTrue(captured_page.is_closed())
        self.assertIsNone(runner.page)


if __name__ == "__main__":
    unittest.main()
