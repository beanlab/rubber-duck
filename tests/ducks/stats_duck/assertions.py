import math
import re


# Check required terms, excluded terms, and question form in a model response.
def assert_text(value: str, expected: dict) -> None:
    normalized = value.casefold()
    missing = [
        term for term in expected.get("contains_all", []) if term.casefold() not in normalized
    ]
    excluded = [
        term for term in expected.get("excludes", []) if term.casefold() in normalized
    ]
    assert not missing, f"missing {missing}; received {value!r}"
    assert not excluded, f"contained excluded terms {excluded}; received {value!r}"
    assert not expected.get("question", False) or "?" in value, (
        f"expected a question; received {value!r}"
    )


# Read the delivered scalar and reject missing or ambiguous numerical output.
def read_scalar(deliveries: list[dict]) -> float:
    text = "\n".join(event["text"] for event in deliveries if event["kind"] == "text")
    numbers = re.findall(r"(?<![\w.])[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?(?![\w.])", text)
    assert len(numbers) == 1, f"Expected exactly one scalar, received {text!r}"
    value = float(numbers[0])
    assert math.isfinite(value), f"Expected a finite result, received {text!r}"
    return value
