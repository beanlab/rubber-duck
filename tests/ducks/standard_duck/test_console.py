"""Keep the direct pytest quality summary readable."""

from .console import print_prompt_summary


def test_prompt_summary_lists_every_case(capsys):
    passing = {"tests": {"usefulness": {"rating": "pass"}},
               "summary": {"passed": True, "score": 1.0, "blocking_tests": []}}
    failing = {"tests": {"usefulness": {"rating": "fail"}},
               "summary": {"passed": False, "score": 0, "blocking_tests": ["usefulness"]}}
    print_prompt_summary([passing, failing], cases=[{"id": "passing-case"}, {"id": "failing-case"}])
    output = capsys.readouterr().out
    assert "PASS  passing-case (1/1 checks passed)" in output
    assert "FAIL  failing-case (0/1 checks passed)" in output
    assert "Cases passed: 1/2" in output
