import unittest

from backend.app.schemas.workflow import CaseDrafts
from backend.app.workflow import verify_cases


class CaseValidationTests(unittest.TestCase):
    def test_shared_steps_do_not_make_different_inputs_duplicates(self):
        values = ["1234567", "123456", "12345678", "", "abcdefg", "123456!", " "]
        template = {
            "title": "Check input length and format",
            "type": "Boundary",
            "priority": "High",
            "objective": "Check acceptance of different inputs",
            "element_ids": ["E1"],
            "preconditions": [],
            "steps": [{"action": "Enter the test data", "expected_result": "Apply the validation rule"}],
            "final_expected_result": "Validation follows the supplied rule",
        }
        draft = CaseDrafts.model_validate({
            "status": "ready_for_review",
            "test_cases": [{**template, "test_data": [value]} for value in values],
        })

        self.assertEqual([case.test_data[0] for case in draft.test_cases], values)
        verify_cases(draft.test_cases, {"E1"})
        with self.assertRaisesRegex(ValueError, "Duplicate test cases"):
            verify_cases([draft.test_cases[0], draft.test_cases[0]], {"E1"})
