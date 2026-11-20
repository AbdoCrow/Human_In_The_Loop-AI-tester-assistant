import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from fastapi import HTTPException
from pydantic import ValidationError

from backend.app.persistence import (
    InspectionNotFoundError,
    SessionNotFoundError,
    SessionRepository,
)
from backend.app.routes.scope import save_scope
from backend.app.routes.usage import get_usage
from backend.app.schemas.goals import ScopeRequest
from backend.app.schemas.inspection import InspectionResponse
from backend.app.schemas.model_usage import ModelUsage
from backend.app.schemas.sessions import Session


def make_inspection(inspection_id="i1", element_ids=("E1", "E2"), url="https://example.com"):
    return InspectionResponse(
        inspection_id=inspection_id,
        url=url,
        inspected_at=datetime.now(timezone.utc),
        elements=[
            {
                "element_id": element_id,
                "label": f"button {element_id}",
                "role": "button",
                "locator": f"get_by_role('button', name='{element_id}')",
                "match_count": 1,
                "extra_field": "kept",
            }
            for element_id in element_ids
        ],
        preview={
            "image_base64": "abc",
            "viewport_width": 10,
            "viewport_height": 10,
            "scroll_x": 0,
            "scroll_y": 0,
            "page_width": 10,
            "page_height": 10,
        },
    )


def make_request(repository):
    # Routes only read the repository from app state, so a stand-in is enough.
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(repository=repository)))


class RepositoryTestCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.database_path = Path(self.folder.name) / "test.db"
        self.repository = SessionRepository(self.database_path)

    def tearDown(self):
        self.repository.close()
        self.folder.cleanup()

    def reopen(self):
        self.repository.close()
        self.repository = SessionRepository(self.database_path)


class SessionRepositoryTests(RepositoryTestCase):
    def test_new_session_is_empty(self):
        self.repository.create_session("s1")
        session = self.repository.get_session("s1")

        self.assertEqual(session.session_id, "s1")
        self.assertEqual(session.inspections, [])
        self.assertEqual(session.selected_element_ids, [])
        self.assertIsNone(session.inspection_id)
        self.assertIsNone(session.testing_goal)
        self.assertEqual(session.assistant_messages, [])

    def test_missing_session_is_reported(self):
        self.assertIsNone(self.repository.get_session("missing"))
        self.assertFalse(self.repository.session_exists("missing"))

        self.repository.create_session("s1")
        self.assertTrue(self.repository.session_exists("s1"))

    def test_saved_data_survives_reopening_the_database(self):
        self.repository.create_session("s1")
        self.repository.add_inspection("s1", make_inspection())
        self.repository.update_session_state("s1", "i1", ["E2", "E1"], "Check buttons")
        self.repository.add_message("s1", {"role": "user", "content": "hi"})

        self.reopen()
        session = self.repository.get_session("s1")

        self.assertEqual(session.inspection_id, "i1")
        self.assertEqual(session.selected_element_ids, ["E2", "E1"])
        self.assertEqual(session.testing_goal, "Check buttons")
        self.assertEqual(session.assistant_messages, [{"role": "user", "content": "hi"}])
        self.assertEqual([e.element_id for e in session.inspections[0].elements], ["E1", "E2"])

    def test_extra_element_fields_are_kept(self):
        self.repository.create_session("s1")
        self.repository.add_inspection("s1", make_inspection())

        element = self.repository.get_session("s1").inspections[0].elements[0]

        self.assertEqual(element.model_dump()["extra_field"], "kept")

    def test_inspections_are_returned_newest_first(self):
        self.repository.create_session("s1")
        self.repository.add_inspection("s1", make_inspection("first"))
        self.repository.add_inspection("s1", make_inspection("second"))

        ids = [item.inspection_id for item in self.repository.get_session("s1").inspections]

        self.assertEqual(ids, ["second", "first"])

    def test_replace_inspection_updates_data_and_keeps_order(self):
        self.repository.create_session("s1")
        self.repository.add_inspection("s1", make_inspection("first"))
        self.repository.add_inspection("s1", make_inspection("second"))

        self.repository.replace_inspection("s1", make_inspection("first", ("E1", "E2", "E3")))
        inspections = self.repository.get_session("s1").inspections

        self.assertEqual([item.inspection_id for item in inspections], ["second", "first"])
        self.assertEqual(len(inspections[1].elements), 3)

    def test_save_session_inserts_new_and_updates_existing_without_duplicates(self):
        self.repository.create_session("s1")
        session = self.repository.get_session("s1")

        session.inspections.insert(0, make_inspection("first"))
        session.inspection_id = "first"
        session.selected_element_ids = ["E1"]
        session.testing_goal = "Goal"
        self.repository.save_session(session)

        # Reopen before another repository operation can commit a pending write.
        self.reopen()
        session = self.repository.get_session("s1")
        self.assertEqual([item.inspection_id for item in session.inspections], ["first"])
        self.assertEqual(session.inspection_id, "first")
        self.assertEqual(session.selected_element_ids, ["E1"])
        self.assertEqual(session.testing_goal, "Goal")
        session.inspections.insert(0, make_inspection("second"))
        session.inspection_id = "second"
        session.selected_element_ids = []
        session.testing_goal = None
        self.repository.save_session(session)

        self.reopen()
        saved = self.repository.get_session("s1")

        self.assertEqual([item.inspection_id for item in saved.inspections], ["second", "first"])
        self.assertEqual(saved.inspection_id, "second")
        self.assertEqual(saved.selected_element_ids, [])
        self.assertIsNone(saved.testing_goal)

    def test_unknown_session_is_rejected(self):
        with self.assertRaises(SessionNotFoundError):
            self.repository.add_inspection("missing", make_inspection())

        with self.assertRaises(SessionNotFoundError):
            self.repository.update_session_state("missing", None, [], None)

        with self.assertRaises(SessionNotFoundError):
            self.repository.add_message("missing", "hello")

        with self.assertRaises(SessionNotFoundError):
            self.repository.save_session(Session(session_id="missing"))

    def test_replacing_an_unknown_inspection_is_rejected(self):
        self.repository.create_session("s1")

        with self.assertRaises(InspectionNotFoundError):
            self.repository.replace_inspection("s1", make_inspection("missing"))

    def test_inspection_cannot_be_replaced_through_another_session(self):
        self.repository.create_session("s1")
        self.repository.create_session("s2")
        self.repository.add_inspection("s1", make_inspection("i1"))

        with self.assertRaises(InspectionNotFoundError):
            self.repository.replace_inspection("s2", make_inspection("i1"))


class ScopeRequestTests(unittest.TestCase):
    def test_goal_is_trimmed_and_blank_goal_becomes_none(self):
        self.assertEqual(
            ScopeRequest(inspection_id="i1", testing_goal="  Test login  ").testing_goal,
            "Test login",
        )
        self.assertIsNone(ScopeRequest(inspection_id="i1", testing_goal="   ").testing_goal)
        self.assertIsNone(ScopeRequest(inspection_id="i1").testing_goal)

    def test_selected_ids_are_trimmed_and_deduplicated_in_order(self):
        scope = ScopeRequest(inspection_id="i1", selected_element_ids=[" E2", "E1", "E2 "])

        self.assertEqual(scope.selected_element_ids, ["E2", "E1"])

    def test_empty_selection_is_allowed(self):
        self.assertEqual(ScopeRequest(inspection_id="i1").selected_element_ids, [])

    def test_invalid_input_is_rejected(self):
        with self.assertRaises(ValidationError):
            ScopeRequest(inspection_id="")

        with self.assertRaises(ValidationError):
            ScopeRequest(inspection_id="i1", selected_element_ids=["  "])

        with self.assertRaises(ValidationError):
            ScopeRequest(inspection_id="i1", testing_goal="x" * 2001)

        with self.assertRaises(ValidationError):
            ScopeRequest(inspection_id="i1", selected_element_ids=[f"E{n}" for n in range(201)])


class ScopeEndpointTests(RepositoryTestCase, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        RepositoryTestCase.setUp(self)
        self.repository.create_session("s1")
        self.repository.add_inspection("s1", make_inspection("i1"))
        self.request = make_request(self.repository)

    def tearDown(self):
        RepositoryTestCase.tearDown(self)

    async def test_valid_scope_is_saved(self):
        scope = ScopeRequest(
            inspection_id="i1", selected_element_ids=["E2", "E1"], testing_goal="Check buttons",
        )

        response = await save_scope("s1", scope, self.request)
        session = self.repository.get_session("s1")

        self.assertEqual(response.selected_element_ids, ["E2", "E1"])
        self.assertEqual(session.inspection_id, "i1")
        self.assertEqual(session.selected_element_ids, ["E2", "E1"])
        self.assertEqual(session.testing_goal, "Check buttons")

    async def test_scope_can_be_cleared(self):
        await save_scope(
            "s1",
            ScopeRequest(inspection_id="i1", selected_element_ids=["E1"], testing_goal="Goal"),
            self.request,
        )
        await save_scope("s1", ScopeRequest(inspection_id="i1"), self.request)
        session = self.repository.get_session("s1")

        self.assertEqual(session.selected_element_ids, [])
        self.assertIsNone(session.testing_goal)

    async def test_unknown_element_is_rejected_and_nothing_is_saved(self):
        scope = ScopeRequest(inspection_id="i1", selected_element_ids=["E1", "nope"])

        with self.assertRaises(HTTPException) as caught:
            await save_scope("s1", scope, self.request)

        self.assertEqual(caught.exception.status_code, 422)
        self.assertIn("nope", caught.exception.detail)
        self.assertEqual(self.repository.get_session("s1").selected_element_ids, [])

    async def test_unknown_inspection_is_rejected(self):
        with self.assertRaises(HTTPException) as caught:
            await save_scope("s1", ScopeRequest(inspection_id="other"), self.request)

        self.assertEqual(caught.exception.status_code, 404)

    async def test_unknown_session_is_rejected(self):
        with self.assertRaises(HTTPException) as caught:
            await save_scope("missing", ScopeRequest(inspection_id="i1"), self.request)

        self.assertEqual(caught.exception.status_code, 404)

    async def test_scope_survives_reopening_the_database(self):
        await save_scope(
            "s1",
            ScopeRequest(inspection_id="i1", selected_element_ids=["E1"], testing_goal="Goal"),
            self.request,
        )
        self.reopen()
        session = self.repository.get_session("s1")

        self.assertEqual(session.selected_element_ids, ["E1"])
        self.assertEqual(session.testing_goal, "Goal")


class ModelUsageTests(RepositoryTestCase):
    def setUp(self):
        super().setUp()
        self.repository.create_session("s1")

    def test_session_without_calls_has_an_empty_summary(self):
        summary = self.repository.get_usage_summary("s1")

        self.assertEqual(summary.call_count, 0)
        self.assertEqual(summary.fresh_call_count, 0)
        self.assertIsNone(summary.total_tokens)
        self.assertIsNone(summary.average_response_time_ms)
        self.assertFalse(summary.tokens_estimated)

    def test_summary_counts_only_fresh_calls_for_tokens_and_time(self):
        self.repository.add_model_call(
            "s1", ModelUsage(model="m", total_tokens=100, response_time_ms=1200), "i1",
        )
        self.repository.add_model_call(
            "s1",
            ModelUsage(model="m", total_tokens=50, tokens_estimated=True, response_time_ms=800),
            "i1",
        )
        self.repository.add_model_call(
            "s1", ModelUsage(model="m", total_tokens=999, response_time_ms=1, reused=True), "i1",
        )

        summary = self.repository.get_usage_summary("s1")

        self.assertEqual(summary.call_count, 3)
        self.assertEqual(summary.fresh_call_count, 2)
        self.assertEqual(summary.reused_call_count, 1)
        self.assertEqual(summary.total_tokens, 150)
        self.assertTrue(summary.tokens_estimated)
        self.assertEqual(summary.average_response_time_ms, 1000.0)

    def test_summary_can_be_limited_to_one_inspection(self):
        self.repository.add_model_call(
            "s1", ModelUsage(model="m", total_tokens=100, response_time_ms=1000), "i1",
        )
        self.repository.add_model_call(
            "s1", ModelUsage(model="m", total_tokens=40, response_time_ms=200), "i2",
        )

        page_summary = self.repository.get_usage_summary("s1", "i2")

        self.assertEqual(page_summary.call_count, 1)
        self.assertEqual(page_summary.total_tokens, 40)
        self.assertEqual(page_summary.average_response_time_ms, 200.0)
        self.assertEqual(self.repository.get_usage_summary("s1").call_count, 2)

    def test_saved_calls_keep_their_details(self):
        call_id = self.repository.add_model_call(
            "s1",
            ModelUsage(model="m", provider="local", setup="8 GB GPU", response_time_ms=10),
            inspection_id="i1",
            element_ids=["E1", "E2"],
            purpose="goal",
        )

        call = self.repository.list_model_calls("s1")[0]

        self.assertEqual(call.call_id, call_id)
        self.assertEqual(call.element_ids, ["E1", "E2"])
        self.assertEqual(call.purpose, "goal")
        self.assertEqual(call.provider, "local")
        self.assertEqual(call.setup, "8 GB GPU")
        self.assertFalse(call.reused)

    def test_unknown_session_is_rejected(self):
        with self.assertRaises(SessionNotFoundError):
            self.repository.add_model_call("missing", ModelUsage(model="m", response_time_ms=1))

    def test_invalid_usage_is_rejected(self):
        with self.assertRaises(ValidationError):
            ModelUsage(model="m", response_time_ms=-1)

        with self.assertRaises(ValidationError):
            ModelUsage(model="", response_time_ms=1)

        with self.assertRaises(ValidationError):
            ModelUsage(model="m", total_tokens=-5, response_time_ms=1)

    def test_calls_are_deleted_with_their_session(self):
        self.repository.add_model_call("s1", ModelUsage(model="m", response_time_ms=1))
        connection = self.repository._connection
        connection.execute("DELETE FROM sessions WHERE session_id = 's1'")
        connection.commit()

        remaining = connection.execute("SELECT COUNT(*) FROM model_calls").fetchone()[0]

        self.assertEqual(remaining, 0)


class UsageEndpointTests(RepositoryTestCase, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        RepositoryTestCase.setUp(self)
        self.repository.create_session("s1")
        self.request = make_request(self.repository)

    def tearDown(self):
        RepositoryTestCase.tearDown(self)

    async def test_returns_calls_and_summary(self):
        self.repository.add_model_call(
            "s1", ModelUsage(model="m", total_tokens=10, response_time_ms=100), "i1",
        )

        response = await get_usage("s1", self.request)
        page_response = await get_usage("s1", self.request, "other")

        self.assertEqual(len(response.calls), 1)
        self.assertEqual(response.summary.call_count, 1)
        self.assertEqual(page_response.calls, [])
        self.assertEqual(page_response.summary.call_count, 0)

    async def test_unknown_session_is_rejected(self):
        with self.assertRaises(HTTPException) as caught:
            await get_usage("missing", self.request)

        self.assertEqual(caught.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
