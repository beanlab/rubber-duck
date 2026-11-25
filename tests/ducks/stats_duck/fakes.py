"""Deterministic provider responses for Stats stage and workflow cases."""

from tests.drivers.provider import response


def decision(description=None, missing=None):
    return {"analysis_requested": description is not None,
            "analysis_description": description, "missing_information": missing}


def analysis_responses(order, code):
    return [response(decision("Calculate the requested statistics from cereal.")),
            response(order), response(code)]


def dataset_responses(*, usage=True):
    return [response(decision("List available datasets."), usage=usage),
            response({"action": "list_datasets", "data": None}, usage=usage)]
