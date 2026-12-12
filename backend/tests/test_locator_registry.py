import ast
import unittest

from backend.app.agents.coder import (
    LocatorRegistryError,
    build_verified_locator_registry,
    canonicalize_python_locator,
    render_python_locator,
    suggest_property_name,
)


class VerifiedLocatorRegistryStage2Tests(unittest.TestCase):
    def test_renders_all_supported_playwright_locator_kinds(self):
        self.assertEqual(
            render_python_locator({"kind": "testid", "value": "login-email"}),
            'self.page.get_by_test_id("login-email")',
        )
        self.assertEqual(
            render_python_locator({"kind": "role", "role": "button", "name": "Sign In"}),
            'self.page.get_by_role("button", name="Sign In", exact=True)',
        )
        self.assertEqual(
            render_python_locator({"kind": "label", "value": "Work Email"}),
            'self.page.get_by_label("Work Email", exact=True)',
        )
        self.assertEqual(
            render_python_locator({"kind": "placeholder", "value": "you@example.com"}),
            'self.page.get_by_placeholder("you@example.com", exact=True)',
        )
        self.assertEqual(
            render_python_locator({"kind": "text", "value": "Forgot password?"}),
            'self.page.get_by_text("Forgot password?", exact=True)',
        )
        self.assertEqual(
            render_python_locator({"kind": "css", "selector": "#email-input"}),
            'self.page.locator("#email-input")',
        )

    def test_safely_escapes_quotes_and_injection_payloads_in_attributes(self):
        malicious = 'x"); import os; os.system("calc"); ("'
        rendered = render_python_locator({"kind": "testid", "value": malicious})
        # Must parse as one single Call node whose single string argument equals `malicious`.
        expr = ast.parse(rendered, mode="eval").body
        self.assertIsInstance(expr, ast.Call)
        self.assertEqual(len(expr.args), 1)
        self.assertIsInstance(expr.args[0], ast.Constant)
        self.assertEqual(expr.args[0].value, malicious)

    def test_supports_phase1_reusable_locator_fallback(self):
        registry = build_verified_locator_registry([
            {
                "element_id": "E1",
                "label": 'textbox "Email"',
                "role": "textbox",
                "reusable_locator": 'input[name="email"]',
                "match_count": 1,
            },
        ])
        self.assertEqual(registry["E1"]["locator_strategy"], {"kind": "css", "selector": 'input[name="email"]'})
        self.assertEqual(registry["E1"]["python_locator"], 'self.page.locator("input[name=\\"email\\"]")')
        self.assertEqual(registry["E1"]["suggested_property"], "email_textbox")

        # Also supports `routes/assistant.py:selected_context()` dict under key `locator`.
        assistant_ctx_registry = build_verified_locator_registry([
            {
                "element_id": "E1",
                "label": 'textbox "Email"',
                "role": "textbox",
                "locator": {"kind": "css", "selector": "#email-input"},
                "match_count": 1,
            },
        ])
        self.assertEqual(assistant_ctx_registry["E1"]["python_locator"], 'self.page.locator("#email-input")')

    def test_rejects_non_unique_bool_or_unverified_elements(self):
        with self.assertRaisesRegex(LocatorRegistryError, "match_count=2"):
            build_verified_locator_registry([
                {
                    "element_id": "E1",
                    "label": 'button "Save"',
                    "locator_strategy": {"kind": "css", "selector": ".save"},
                    "match_count": 2,
                },
            ])

        with self.assertRaisesRegex(LocatorRegistryError, "match_count=True"):
            build_verified_locator_registry([
                {
                    "element_id": "E1",
                    "label": 'button "Save"',
                    "locator_strategy": {"kind": "css", "selector": "#save"},
                    "match_count": True,
                },
            ])

        with self.assertRaisesRegex(LocatorRegistryError, "missing verified locator_strategy"):
            build_verified_locator_registry([
                {
                    "element_id": "E1",
                    "label": 'button "Save"',
                    "reusable_locator": "<Locator frame=<Frame ...>>",
                    "match_count": 1,
                },
            ])

    def test_selected_ids_filtering_and_missing_id_rejection(self):
        elements = [
            {
                "element_id": "E1",
                "label": 'textbox "Email"',
                "role": "textbox",
                "locator_strategy": {"kind": "testid", "value": "login-email"},
                "match_count": 1,
            },
            {
                "element_id": "E2",
                "label": 'button "Ambiguous"',
                "role": "button",
                "locator_strategy": {"kind": "css", "selector": ".btn"},
                "match_count": 3,
            },
        ]
        # Selecting only E1 succeeds even though unselected E2 is non-unique.
        registry = build_verified_locator_registry(elements, selected_ids=["E1", "E1"])
        self.assertEqual(list(registry.keys()), ["E1"])

        with self.assertRaisesRegex(LocatorRegistryError, "E99"):
            build_verified_locator_registry(elements, selected_ids=["E1", "E99"])

    def test_property_name_generation_handles_collisions_digits_and_keywords(self):
        used: set[str] = set()
        first = suggest_property_name(label='button "Submit"', role="button", element_id="E1", used_names=used)
        second = suggest_property_name(label='button "Submit"', role="button", element_id="E2", used_names=used)
        numeric = suggest_property_name(label="123", role=None, element_id="E3", used_names=used)
        kw = suggest_property_name(label="class", role=None, element_id="E4", used_names=used)

        self.assertEqual(first, "submit_button")
        self.assertEqual(second, "submit_button_e2")
        self.assertEqual(numeric, "el_123")
        self.assertEqual(kw, "class_el")

    def test_canonicalize_python_locator_normalizes_quotes_and_spaces(self):
        a = canonicalize_python_locator("self.page.get_by_role( 'button', name='Sign In', exact=True )")
        b = canonicalize_python_locator('self.page.get_by_role("button", name="Sign In", exact=True)')
        self.assertEqual(a, b)
