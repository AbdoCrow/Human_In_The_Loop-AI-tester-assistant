"""Test suites: independent version lineages for different goals on the same site."""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.app import persistence
from backend.app.persistence import (
    ARTIFACT_VERSIONS_DDL,
    ARTIFACT_VERSIONS_TRIGGER_DDL,
    SCHEMA,
    SCHEMA_VERSION,
    TEST_SUITES_DDL,
    ArtifactVersionNotFoundError,
    SessionRepository,
    SuiteRequiredError,
    TestSuiteNotFoundError,
    suite_key,
)
from backend.app.routes.code import router as code_router
from backend.app.routes.versions import router as versions_router
from backend.app.versioning import prepare_restored_artifact
from backend.tests.phase2_fixtures import CODE, Phase2Env
from backend.tests.test_code_api import ELEMENTS, GRAPH, LOGIN_PLAN, STRONGER_SPEC, VALID, coder_returning


LOGIN = ("http://127.0.0.1:8000/v1", "The login form starts empty.")
SEARCH = ("http://127.0.0.1:8000/v1", "Search returns matching products.")
SEARCH_CODE = {**CODE, "test_spec_code": CODE["test_spec_code"] + "\n# search suite\n"}


class SuiteIdentityTests(unittest.TestCase):
    def test_cosmetic_differences_map_to_the_same_suite(self):
        base = suite_key("http://127.0.0.1:8000/v1", "Login form starts empty")
        self.assertEqual(base, suite_key("HTTP://127.0.0.1:8000/v1/", "  login   FORM starts empty "))
        self.assertEqual(base, suite_key("http://127.0.0.1:8000/v1#top", "Login form starts empty"))

    def test_goal_and_page_both_define_a_suite(self):
        base = suite_key("http://127.0.0.1:8000/v1", "Login form starts empty")
        self.assertNotEqual(base, suite_key("http://127.0.0.1:8000/v1", "Search works"))
        self.assertNotEqual(base, suite_key("http://127.0.0.1:8000/v2", "Login form starts empty"))
        self.assertNotEqual(base, suite_key("http://127.0.0.1:8000/V1", "Login form starts empty"))


class SuiteStorageTests(unittest.TestCase):
    def setUp(self):
        self.env = Phase2Env(versions_router)
        self.env.seed_session("s1")
        self.env.seed_session("s2")
        self.repo = self.env.repo
        self.login = self.suite(*LOGIN)
        self.search = self.suite(*SEARCH)

    def tearDown(self):
        self.env.close()

    def suite(self, url, goal, session_id="s1"):
        return self.repo.get_or_create_test_suite(session_id, url=url, testing_goal=goal)

    def code(self, suite, content=CODE, **kwargs):
        return self.env.save_version(suite_id=suite.suite_id, content=content, **kwargs)

    def test_reapproving_the_same_goal_reuses_its_suite(self):
        again = self.suite("http://127.0.0.1:8000/v1/", "  the login FORM starts empty. ")
        self.assertEqual(again.suite_id, self.login.suite_id)
        self.assertEqual(len(self.repo.list_test_suites("s1")), 2)
        self.assertEqual(self.suite(*LOGIN, session_id="s2").session_id, "s2")

    def test_each_suite_numbers_its_own_versions(self):
        login_v1 = self.code(self.login)
        search_v1 = self.code(self.search, SEARCH_CODE)
        login_v2 = self.code(self.login, parent_version_id=login_v1.version_id)
        self.assertEqual([v.version_number for v in (login_v1, search_v1, login_v2)], [1, 1, 2])

        suites = {s.suite_id: s for s in self.repo.list_test_suites("s1")}
        self.assertEqual(suites[self.login.suite_id].latest_code_version, 2)
        self.assertEqual(suites[self.search.suite_id].latest_code_version, 1)
        self.assertIsNone(suites[self.search.suite_id].latest_plan_version)

        head = self.repo.get_head_artifact_version("s1", "playwright_code", self.search.suite_id)
        self.assertEqual(head.version_id, search_v1.version_id)

    def test_versions_inherit_the_suite_of_their_lineage(self):
        search_v1 = self.code(self.search, SEARCH_CODE)
        edit = self.env.save_version(source_action="human_edit", parent_version_id=search_v1.version_id)
        self.assertEqual(edit.suite_id, self.search.suite_id)
        self.assertEqual(edit.version_number, 2)

    def test_links_can_never_cross_suites(self):
        login_v1 = self.code(self.login)
        for link in ("parent_version_id", "restored_from_version_id"):
            with self.assertRaises(ArtifactVersionNotFoundError, msg=link):
                self.code(self.search, SEARCH_CODE, **{link: login_v1.version_id})

    def test_restore_cannot_use_another_suites_head(self):
        login_v1 = self.code(self.login)
        search_v1 = self.code(self.search, SEARCH_CODE)
        with self.assertRaises(ValueError):
            prepare_restored_artifact(login_v1, search_v1)

    def test_number_lookups_need_a_suite_once_there_are_several(self):
        self.code(self.login)
        self.code(self.search, SEARCH_CODE)
        with self.assertRaises(SuiteRequiredError):
            self.repo.get_artifact_version("s1", "playwright_code", 1)
        with self.assertRaises(SuiteRequiredError):
            self.repo.list_artifact_versions("s1", "playwright_code")

    def test_another_sessions_suite_is_not_found(self):
        foreign = self.suite(*LOGIN, session_id="s2")
        with self.assertRaises(TestSuiteNotFoundError):
            self.repo.list_artifact_versions("s1", "playwright_code", foreign.suite_id)
        with self.assertRaises(TestSuiteNotFoundError):
            self.code(foreign)


class SuiteApiTests(unittest.TestCase):
    def setUp(self):
        self.env = Phase2Env(versions_router, code_router)
        self.env.seed_session("s1", elements=ELEMENTS)
        self.env.seed_session("s2", elements=ELEMENTS)
        self.repo = self.env.repo
        self.client = self.env.client
        self.suites = {}
        for name, (url, goal) in (("login", LOGIN), ("search", SEARCH)):
            suite = self.repo.get_or_create_test_suite("s1", url=url, testing_goal=goal)
            plan = self.env.save_version(
                artifact_type="test_plan", content=LOGIN_PLAN,
                approval_status="approved", suite_id=suite.suite_id,
            )
            self.suites[name] = (suite.suite_id, plan.version_id)

    def tearDown(self):
        self.env.close()

    def url(self, path, session_id="s1"):
        return f"/sessions/{session_id}{path}"

    def generate(self, name):
        suite_id, plan_id = self.suites[name]
        with patch(f"{GRAPH}.generate_pom_code", new=coder_returning(VALID)):
            response = self.client.post(self.url("/code/generate"), json={"plan_version_id": plan_id})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def in_suite(self, name):
        return {"suite_id": self.suites[name][0]}

    def test_lists_suites_with_their_latest_versions(self):
        self.generate("login")
        body = self.client.get(self.url("/suites")).json()
        self.assertEqual([s["name"] for s in body], [LOGIN[1], SEARCH[1]])
        self.assertEqual([(s["latest_plan_version"], s["latest_code_version"]) for s in body],
                         [(1, 1), (1, None)])
        self.assertEqual(self.client.get(self.url("/suites", "nope")).status_code, 404)

    def test_code_generated_from_a_plan_lands_in_the_plans_suite(self):
        login = self.generate("login")
        search = self.generate("search")
        self.assertEqual((login["suite_id"], login["version_number"]), (self.suites["login"][0], 1))
        self.assertEqual((search["suite_id"], search["version_number"]), (self.suites["search"][0], 1))
        # Search v1 is the first of its own lineage, not a child of login v1.
        self.assertIsNone(search["parent_version_id"])

    def test_number_routes_require_suite_id_once_ambiguous(self):
        self.generate("login")
        self.generate("search")
        ambiguous = [
            self.client.get(self.url("/artifacts/playwright_code/versions")),
            self.client.get(self.url("/artifacts/playwright_code/versions/1")),
            self.client.get(self.url("/artifacts/playwright_code/diff"),
                            params={"from_version": 1, "to_version": 1}),
            self.client.post(self.url("/artifacts/playwright_code/versions/1/restore")),
            self.client.post(self.url("/code/versions/1/approve"), json={"decision": "approve"}),
            self.client.post(self.url("/code/versions/1/edit"), json={
                "page_object_code": VALID.page_object_code, "test_spec_code": STRONGER_SPEC,
            }),
        ]
        self.assertEqual([r.status_code for r in ambiguous], [422] * len(ambiguous))
        self.assertTrue(all("suite_id" in r.json()["detail"] for r in ambiguous))

    def test_history_edit_and_restore_stay_inside_one_suite(self):
        login_v1 = self.generate("login")
        search_v1 = self.generate("search")
        edit = self.client.post(self.url("/code/versions/1/edit"), params=self.in_suite("login"), json={
            "page_object_code": VALID.page_object_code, "test_spec_code": STRONGER_SPEC,
        }).json()
        self.assertEqual((edit["suite_id"], edit["version_number"]), (login_v1["suite_id"], 2))
        self.assertEqual(edit["parent_version_id"], login_v1["version_id"])

        restored = self.client.post(
            self.url("/artifacts/playwright_code/versions/1/restore"), params=self.in_suite("login"),
        ).json()
        self.assertEqual(restored["version_number"], 3)
        self.assertEqual(restored["restored_from_version_id"], login_v1["version_id"])

        search_history = self.client.get(
            self.url("/artifacts/playwright_code/versions"), params=self.in_suite("search"),
        ).json()
        self.assertEqual([v["version_id"] for v in search_history], [search_v1["version_id"]])

        # Restoring the search head is refused; it never reaches into the login lineage.
        refused = self.client.post(
            self.url("/artifacts/playwright_code/versions/1/restore"), params=self.in_suite("search"),
        )
        self.assertEqual(refused.status_code, 409)

        diff = self.client.get(self.url("/artifacts/playwright_code/diff"), params={
            "from_version": 1, "to_version": 2, **self.in_suite("login"),
        }).json()
        self.assertTrue(any(line["kind"] == "added" for line in diff["lines"]))

    def test_approval_targets_the_version_of_the_chosen_suite(self):
        login_v1 = self.generate("login")
        search_v1 = self.generate("search")
        approved = self.client.post(
            self.url("/code/versions/1/approve"), params=self.in_suite("search"),
            json={"decision": "approve"},
        ).json()
        self.assertEqual(approved["version_id"], search_v1["version_id"])
        login = self.repo.get_artifact_version_by_id("s1", login_v1["version_id"])
        self.assertEqual(login.approval_status, "pending_review")

    def test_another_sessions_suite_id_is_not_found(self):
        foreign = self.repo.get_or_create_test_suite("s2", url=LOGIN[0], testing_goal=LOGIN[1])
        response = self.client.get(
            self.url("/artifacts/playwright_code/versions"), params={"suite_id": foreign.suite_id},
        )
        self.assertEqual(response.status_code, 404)


# Phase 2 (schema v2) shape of artifact_versions: no suites, one chain per session.
V2_ARTIFACT_VERSIONS_DDL = ARTIFACT_VERSIONS_DDL.replace(
    "    suite_id TEXT NOT NULL REFERENCES test_suites(suite_id),\n", "",
).replace(
    "UNIQUE (session_id, artifact_type, suite_id, version_number)",
    "UNIQUE (session_id, artifact_type, version_number)",
)
V2_TRIGGER_DDL = ARTIFACT_VERSIONS_TRIGGER_DDL.replace("    OR NEW.suite_id IS NOT OLD.suite_id\n", "")
V2_SCHEMA = (
    SCHEMA.replace(TEST_SUITES_DDL, "")
    .replace(ARTIFACT_VERSIONS_DDL, V2_ARTIFACT_VERSIONS_DDL)
    .replace(ARTIFACT_VERSIONS_TRIGGER_DDL, V2_TRIGGER_DDL)
)
NOW = "2026-12-13T00:00:00+00:00"


class SuiteMigrationTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name) / "v2.db"
        self.build_v2_file()

    def tearDown(self):
        self.folder.cleanup()

    def build_v2_file(self):
        self.assertNotIn("suite_id", V2_SCHEMA)
        connection = sqlite3.connect(self.path)
        connection.executescript(V2_SCHEMA)
        connection.executescript(f"""
            PRAGMA user_version = 2;
            INSERT INTO sessions (session_id, created_at) VALUES ('s1', '{NOW}'), ('s2', '{NOW}');
            INSERT INTO inspection_snapshots
                (snapshot_id, session_id, source_inspection_id, url, created_at, content_sha256, data)
            VALUES ('snap', 's1', 'i1', 'http://x', '{NOW}', 'h', '{{}}');
            INSERT INTO artifact_versions
                (version_id, session_id, inspection_id, snapshot_id, artifact_type, version_number,
                 parent_version_id, source_action, approval_status, approved_at, created_at,
                 content, canonical_text, content_sha256, validation)
            VALUES
                ('plan1', 's1', 'i1', 'snap', 'test_plan', 1, NULL, 'ai_generated', 'approved',
                 '{NOW}', '{NOW}', '{{}}', 'plan', 'p', NULL),
                ('code1', 's1', 'i1', 'snap', 'playwright_code', 1, NULL, 'ai_generated', 'approved',
                 '{NOW}', '{NOW}', '{{}}', 'one', 'c1', '{{"passed": true}}'),
                ('code2', 's1', 'i1', 'snap', 'playwright_code', 2, 'code1', 'human_edit',
                 'pending_review', NULL, '{NOW}', '{{}}', 'two', 'c2', NULL),
                ('other1', 's2', 'i9', NULL, 'playwright_code', 1, NULL, 'ai_generated',
                 'pending_review', NULL, '{NOW}', '{{}}', 'other', 'o1', NULL);
            INSERT INTO execution_runs
                (run_id, session_id, code_version_id, target_url, status, started_at,
                 execution_duration_ms)
            VALUES ('run1', 's1', 'code1', 'http://x', 'passed', '{NOW}', 1200);
            INSERT INTO maintenance_reports
                (report_id, session_id, baseline_snapshot_id, rescan_inspection_id, code_version_id,
                 status, created_at, updated_at, data, applied_code_version_id)
            VALUES ('rep1', 's1', 'snap', 'i2', 'code1', 'applied', '{NOW}', '{NOW}', '{{}}', 'code2');
        """)
        connection.close()

    def raw(self, statement, params=()):
        connection = sqlite3.connect(self.path)
        try:
            return connection.execute(statement, params).fetchall()
        finally:
            connection.close()

    def test_v2_file_is_rebuilt_without_losing_or_relinking_anything(self):
        before = self.raw("SELECT version_id, version_number, parent_version_id, content_sha256 "
                          "FROM artifact_versions ORDER BY version_id")
        repo = SessionRepository(self.path)
        try:
            after = self.raw("SELECT version_id, version_number, parent_version_id, content_sha256 "
                             "FROM artifact_versions ORDER BY version_id")
            self.assertEqual(after, before)
            self.assertEqual(self.raw("PRAGMA user_version"), [(SCHEMA_VERSION,)])
            self.assertEqual(self.raw("PRAGMA foreign_key_check"), [])

            # One default suite per session, holding every old version.
            for session_id, count in (("s1", 3), ("s2", 1)):
                suites = repo.list_test_suites(session_id)
                self.assertEqual([s.name for s in suites], [persistence.DEFAULT_SUITE_NAME])
                self.assertEqual(suites[0].version_count, count)

            # Runs and reports still resolve to the same versions.
            self.assertEqual(repo.get_execution_run("s1", "run1").code_version_id, "code1")
            self.assertEqual(
                self.raw("SELECT code_version_id, applied_code_version_id FROM maintenance_reports"),
                [("code1", "code2")],
            )

            # Old numbers still work without suite_id, and numbering continues.
            self.assertEqual(repo.get_artifact_version("s1", "playwright_code", 2).version_id, "code2")
            v3 = repo.create_artifact_version(
                "s1", artifact_type="playwright_code", inspection_id="i1", source_action="restored",
                content={"x": 1}, canonical_text="three", parent_version_id="code2",
                restored_from_version_id="code1",
            )
            self.assertEqual(v3.version_number, 3)

            # Immutability survives the rebuild.
            with self.assertRaises(sqlite3.IntegrityError):
                with repo._transaction() as connection:
                    connection.execute("UPDATE artifact_versions SET content = '{}' WHERE version_id = 'code1'")
            with self.assertRaises(sqlite3.IntegrityError):
                with repo._transaction() as connection:
                    connection.execute("UPDATE artifact_versions SET suite_id = 'x' WHERE version_id = 'code2'")
        finally:
            repo.close()

    def test_migration_is_idempotent(self):
        SessionRepository(self.path).close()
        SessionRepository(self.path).close()
        self.assertEqual(self.raw("SELECT COUNT(*) FROM test_suites"), [(2,)])
        self.assertEqual(self.raw("SELECT COUNT(*) FROM artifact_versions"), [(4,)])

    def test_failed_rebuild_rolls_back_and_keeps_the_v2_file(self):
        with patch.object(persistence, "ARTIFACT_VERSIONS_TRIGGER_DDL", "CREATE TRIGGER broken"):
            with self.assertRaises(sqlite3.Error):
                SessionRepository(self.path)

        columns = {row[1] for row in self.raw("PRAGMA table_info(artifact_versions)")}
        self.assertNotIn("suite_id", columns)
        self.assertEqual(self.raw("PRAGMA user_version"), [(2,)])
        self.assertEqual(self.raw("SELECT COUNT(*) FROM artifact_versions"), [(4,)])
        self.assertEqual(self.raw("SELECT name FROM sqlite_master WHERE name = 'artifact_versions_v3'"), [])

        # The next start (with the real DDL) completes the migration.
        SessionRepository(self.path).close()
        self.assertEqual(self.raw("PRAGMA user_version"), [(SCHEMA_VERSION,)])


if __name__ == "__main__":
    unittest.main()
