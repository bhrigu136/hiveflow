import csv

import pytest

from scripts.pilot_counts import FIELDS, summarize


def report(*lines):
    return summarize(csv.DictReader(lines, fieldnames=FIELDS))


def test_weighted_completion_and_first_blocker():
    assert report("3,2,0,0,0,1,0,0,0", "1,0,1,0,0,0,0,0,0") == (
        "Completed 2/4 (50.0%). Failed 2.\nStopped at login 1\nStopped at assignment 1"
    )


def test_empty_sample_has_no_rate():
    assert "unavailable" in report()
    assert "unavailable" in report("0,0,0,0,0,0,0,0,0")


@pytest.mark.parametrize("line", [
    "1,1,1,0,0,0,0,0,0", "1,0,0,0,0,0,0,0,0", "0,1,-1,0,0,0,0,0,0",
    "1,1", "1,1,0,0,0,0,0,0,0,extra", "1,1,0,0,0,0,0,0,name",
])
def test_reject_inconsistent_or_identifying_data(line):
    with pytest.raises(ValueError):
        report(line)
