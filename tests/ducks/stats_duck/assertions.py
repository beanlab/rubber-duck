import math
import re


# Read the delivered scalar and reject missing or ambiguous numerical output.
def read_scalar(deliveries: list[dict]) -> float:
    text = "\n".join(event["text"] for event in deliveries if event["kind"] == "text")
    numbers = re.findall(r"(?<![\w.])[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?(?![\w.])", text)
    assert len(numbers) == 1, f"Expected exactly one scalar, received {text!r}"
    value = float(numbers[0])
    assert math.isfinite(value), f"Expected a finite result, received {text!r}"
    return value
