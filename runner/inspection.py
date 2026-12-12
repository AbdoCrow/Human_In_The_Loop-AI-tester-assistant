import base64
import json
from dataclasses import dataclass
from urllib.parse import urlsplit

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator, Page

from runner.locator_validation import generate_verified_locator


INTERACTIVE_SELECTOR = ", ".join(
    [
        "a[href]",
        "button",
        'input:not([type="hidden"])',
        "select",
        "textarea",
        '[contenteditable="true"]',
        '[role="button"]',
        '[role="checkbox"]',
        '[role="combobox"]',
        '[role="link"]',
        '[role="listbox"]',
        '[role="menuitem"]',
        '[role="option"]',
        '[role="radio"]',
        '[role="searchbox"]',
        '[role="slider"]',
        '[role="spinbutton"]',
        '[role="switch"]',
        '[role="tab"]',
        '[role="textbox"]',
    ]
)


@dataclass
class DiscoveredElement:
    record: dict[str, object]
    locator: Locator


def validate_url(url: str) -> str:
    cleaned_url = url.strip()

    try:
        parsed_url = urlsplit(cleaned_url)
        valid_url = parsed_url.scheme in ("http", "https") and parsed_url.hostname
    except ValueError:
        valid_url = False

    if not valid_url:
        raise ValueError("Enter a complete HTTP or HTTPS page URL.")

    return cleaned_url


async def generate_reusable_locator(locator: Locator) -> str | None:
  
    return await locator.evaluate(
        """element => {
            const tag = element.localName;
            const candidates = [];
            const id = element.getAttribute('id');
            if (id) candidates.push('#' + CSS.escape(id));

            for (const attr of ['data-testid', 'data-test', 'data-qa',
                                'name', 'aria-label', 'placeholder']) {
                const value = element.getAttribute(attr);
                if (value) {
                    candidates.push(`${tag}[${attr}=${CSS.escape(value)}]`);
                }
            }

            const type = element.getAttribute('type');
            if (type) {
                candidates.push(`${tag}[type=${CSS.escape(type)}]`);
            }

            if (tag === 'a') {
                const href = element.getAttribute('href');
                if (href) candidates.push(`a[href=${CSS.escape(href)}]`);
            }

            for (const selector of candidates) {
                try {
                    const matches = element.ownerDocument.querySelectorAll(selector);
                    if (matches.length === 1 && matches[0] === element) {
                        return selector;
                    }
                } catch (_) {
                    // Ignore invalid candidates and check the next attribute.
                }
            }
            return null;
        }"""
    )


async def discover_elements(
    page: Page,
    element_ids: dict[str, str] | None = None,
) -> list[DiscoveredElement]:
    if element_ids is None:
        element_ids = {}

    controls = page.locator(INTERACTIVE_SELECTOR)
    control_count = await controls.count()
    discovered_elements = []

    for index in range(control_count):
        source = controls.nth(index)
        try:
            locator, match_count = await generate_verified_locator(source)
            aria_snapshot = await locator.aria_snapshot(timeout=1_000)
            reusable_locator = await generate_reusable_locator(locator)
        except (PlaywrightError, RuntimeError):
            # A control can disappear while a dialog or menu is transitioning.
            continue
        first_line = aria_snapshot.splitlines()[0] if aria_snapshot else ""
        description = first_line.strip().removeprefix("- ").removesuffix(":")
        label = description

        if not label:
            label = (
                await locator.get_attribute("aria-label")
                or await locator.get_attribute("placeholder")
                or str(locator)
            )

        role, _, name = description.partition(" ")
        role = role.rstrip(":")
        accessible_name = None
        if name.startswith('"'):
            try:
                accessible_name, _ = json.JSONDecoder().raw_decode(name)
                # ARIA snapshots can also contain the current input value.
                label = f"{role} {json.dumps(accessible_name, ensure_ascii=False)}"
            except ValueError:
                label = role
        elif description:
            label = role
        strategy = {"kind": "css", "selector": reusable_locator} if reusable_locator else None
        if not strategy and role and accessible_name:
            try:
                candidate = page.get_by_role(role, name=accessible_name, exact=True)
                if await candidate.count() == 1 and await candidate.and_(locator).count() == 1:
                    strategy = {"kind": "role", "role": role, "name": accessible_name}
            except (ValueError, PlaywrightError):
                pass

        locator_text = str(locator)

        # Retain IDs across captures, even when controls are added or removed.
        if locator_text not in element_ids:
            element_ids[locator_text] = f"E{len(element_ids) + 1}"

        # TODO(Member 2): Enrich each element record for Phase 2 maintenance fingerprinting:
        # - Add `fingerprint`: {tag, text, accessible_name, attributes (id, name, data-testid,
        #   data-test, data-qa, type, placeholder, aria-label, href, title, classes),
        #   ancestor_path (up to 5 ancestor descriptors), sibling_index}.
        # - Add ranked `candidate_locators` ordered by Playwright best practice
        #   (data-testid -> role+name -> label -> placeholder -> id -> name -> css).
        record = {
            "element_id": element_ids[locator_text],
            "label": label,
            "role": role or None,
            "locator": locator_text,
            "reusable_locator": reusable_locator,
            "locator_strategy": strategy,
            "match_count": match_count,
        }
        discovered_elements.append(DiscoveredElement(record, locator))

    return discovered_elements


async def read_viewport_state(page: Page) -> dict[str, object]:
    return await page.evaluate(
        """() => ({
            width: window.innerWidth,
            height: window.innerHeight,
            scroll_x: window.scrollX,
            scroll_y: window.scrollY,
            page_width: document.documentElement.scrollWidth,
            page_height: document.documentElement.scrollHeight,
            url: window.location.href
        })"""
    )


async def capture_preview(
    page: Page,
    discovered_elements: list[DiscoveredElement],
) -> dict[str, object]:
    # Screenshot capture waits for fonts, so measure only after fonts are ready too.
    await page.evaluate("() => document.fonts.ready")
    initial_viewport = await read_viewport_state(page)
    elements = []

    for discovered in discovered_elements:
        try:
            # Reading a box does not scroll offscreen controls into view.
            bounding_box = await discovered.locator.bounding_box(timeout=1_000)
        except PlaywrightError:
            bounding_box = None

        elements.append({**discovered.record, "bounding_box": bounding_box})

    screenshot = await page.screenshot(scale="css", full_page=False)
    final_viewport = await read_viewport_state(page)

    if final_viewport != initial_viewport:
        raise RuntimeError("The page moved or resized during capture. Inspect it again.")

    return {
        "url": page.url,
        "elements": elements,
        "preview": {
            "image_base64": base64.b64encode(screenshot).decode("ascii"),
            "viewport_width": initial_viewport["width"],
            "viewport_height": initial_viewport["height"],
            "scroll_x": initial_viewport["scroll_x"],
            "scroll_y": initial_viewport["scroll_y"],
            "page_width": initial_viewport["page_width"],
            "page_height": initial_viewport["page_height"],
        },
    }


async def inspect_page(
    page: Page,
    url: str,
    element_ids: dict[str, str] | None = None,
) -> dict[str, object]:
    inspected_url = validate_url(url)
    response = await page.goto(inspected_url, wait_until="load", timeout=30_000)

    if response is not None and not response.ok:
        raise RuntimeError(f"The page returned HTTP {response.status}.")

    discovered_elements = await discover_elements(page, element_ids)
    return await capture_preview(page, discovered_elements)
