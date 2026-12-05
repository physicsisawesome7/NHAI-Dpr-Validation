"""Unit tests for the rules that decide whether a model statement may be used.

    python -m pytest tests            (or: python -m tests.test_verification)
No network, no model: these exercise only the deterministic checks.
"""
from src.dpr_validate.claims import (
    _cell_verify,
    _labels_agree,
    _norm_value,
    _range_or_distinct_items,
    _rupees_match,
)
from src.dpr_validate.kb_client import infer_codes
from src.llm.verify import find_quote, value_in_quote

TABLE = "| Item | Nos |\n|---|---|\n| Major Bridge | 05 |\n| Minor Bridge | 26 |"


def test_quote_must_be_in_source():
    src = "2.4 Lane Width of Carriageway The standard lane width of project highway shall be 3.5 m."
    assert find_quote("The standard lane width of project highway shall be 3.5 m.", src)[0]
    assert not find_quote("The standard lane width shall be 3.75 m.", src)[0]
    assert not find_quote("05", TABLE)[0]  # too short to verify as text


def test_numbers_must_be_in_quote():
    assert value_in_quote("56.23", "Length of project 56.23 km")
    assert not value_in_quote("56.32", "Length of project 56.23 km")
    assert value_in_quote("4", "Four-Laning with paved shoulders")


def test_table_cell_needs_its_label_on_the_same_row_or_column():
    assert _cell_verify("Major Bridge", 5, TABLE) == "row"
    assert _cell_verify("Minor Bridge", 5, TABLE) == ""
    t = "| Sl | Project Length (KM) | Cost |\n|--|--|--|\n| 2 | 117.66 | 400 |"
    assert _cell_verify("Project Length (KM)", 117.66, t) == "column"
    assert _cell_verify("Project Length (KM)", 400, t) == ""


def test_rupees_and_units():
    assert _rupees_match({"parameter": "total_project_cost_cr", "value": 1252.6832365, "quote": "Rs. 12,52,68,32,365"})
    assert not _rupees_match({"parameter": "eirr_pct", "value": 1252.68, "quote": "Rs. 12,52,68,32,365"})
    assert _norm_value({"parameter": "project_length_km", "value": 56230, "unit": "m"}) == 56.23
    assert _norm_value({"parameter": "civil_cost_cr", "value": 7900795909.5, "unit": "Rs."}) == 790.07959095


def test_different_definitions_are_not_contradictions():
    assert not _labels_agree("Total Estimated Project Cost (A+ii+iii+iv):", "Total Project Cost (B+C+D+E):")
    assert not _labels_agree("Total Civil Cost:", "Total Civil Cost incl. Labour Cess & Utility Shifting")
    assert _labels_agree("Major Bridges", "Major Bridge")
    assert _labels_agree("Road Length", "Length of Project (Km)")


def test_ranges_and_distinct_items_in_one_volume():
    assert _range_or_distinct_items([{"quote": "Design Speed | 80-100 kmph"}, {"quote": "Design Speed | 80-100 kmph"}])
    assert _range_or_distinct_items([{"quote": "minimum subgrade CBR of 8%"}, {"quote": "maximum subgrade CBR of 10%"}])
    assert _range_or_distinct_items([{"quote": "VUP | 07", "label_quote": "VUP"}, {"quote": "LVUP | 12", "label_quote": "LVUP"}])
    assert not _range_or_distinct_items([{"quote": "length: 56.355 km", "label_quote": "Project length"},
                                         {"quote": "Length of Project 56.23", "label_quote": "Length of Project (Km)"}])


def test_question_routed_to_the_code_it_names():
    assert infer_codes("Minimum ROW under IRC:SP:84?") == ["IRC:SP:84"]
    assert infer_codes("design period per IRC 37") == ["IRC:37"]
    assert infer_codes("paved shoulder for a 2-lane highway") == ["IRC:SP:73"]
    assert infer_codes("what is a culvert") == []


if __name__ == "__main__":
    import sys

    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok  ", name)
            except AssertionError as exc:
                fails += 1
                print("FAIL", name, exc)
    sys.exit(1 if fails else 0)
