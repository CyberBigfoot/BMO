import fitz
import pytest


def test_required_number_accepts_zero_and_date_requires_iso_separators():
    from app.editor.form_automation import validate_value
    validate_value("Count", 0, {"required": True, "kind": "number"})
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        validate_value("Date", "20260910", {"kind": "date"})
from app.editor import form_automation as forms


def form_bytes():
    doc = fitz.open()
    page = doc.new_page()
    for i, name in enumerate(("Quantity", "Unit price", "Total", "Date")):
        w = fitz.Widget()
        w.field_name = name
        w.field_type = fitz.PDF_WIDGET_TYPE_TEXT
        w.rect = fitz.Rect(50, 50+i*40, 250, 75+i*40)
        page.add_widget(w)
    return doc.tobytes()


def test_calculation_validation_and_persistence():
    config = {"Total": {"kind": "number", "formula": 'round(field("Quantity") * field("Unit price"), 2)'},
              "Date": {"kind": "date", "required": True}}
    data = forms.save_rules(form_bytes(), config)
    result = forms.fill(data, {"Quantity": "3", "Unit price": "12.50", "Date": "2026-09-10"})
    with fitz.open(stream=result, filetype="pdf") as doc:
        assert forms.values(doc)["Total"] == "37.5"
        assert forms.rules(doc) == config
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        forms.fill(data, {"Date": "not a date"})
    with pytest.raises(ValueError, match="required"):
        forms.fill(data, {})
    with pytest.raises(ValueError, match="Circular"):
        forms.save_rules(form_bytes(), {"Total": {"formula": 'field("Total")'}})
    with pytest.raises(ValueError):
        forms.calculate('__import__("os").system("anything")', {})


def test_round_digits_are_bounded():
    """Formulas come from the PDF; round(1, -10**9) used to freeze the window."""
    assert forms.calculate("round(1234.5678, 2)", {}) == 1234.57
    assert forms.calculate("round(1234, -2)", {}) == 1200
    for formula in ("round(1, -999999999)", "round(1, 16)", "round(1, 2.5)",
                    "round(1, 1e308 * 10)"):
        with pytest.raises(ValueError, match="round digits"):
            forms.calculate(formula, {})


def test_radio_group_exclusivity_after_reopen():
    data = forms.add_radio_group(form_bytes(), 0, "Choice", ["Option A", "Option B"], (300, 50, 500, 120))
    result = forms.fill(data, {"Choice": "Option B"})
    with fitz.open(stream=result, filetype="pdf") as doc:
        widgets = [w for w in doc[0].widgets() if w.field_name == "Choice"]
        assert len(widgets) == 2
        assert all(w.field_type == fitz.PDF_WIDGET_TYPE_RADIOBUTTON for w in widgets)
        assert forms.values(doc)["Choice"] == "Option B"
        assert [doc.xref_get_key(w.xref, "AS")[1] for w in widgets] == ["/Off", "/Option B"]
    result = forms.fill(result, {"Choice": "Option A"})
    with fitz.open(stream=result, filetype="pdf") as doc:
        assert forms.values(doc)["Choice"] == "Option A"


def test_detection_and_explicit_tab_order():
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 70), "Name:")
    page.draw_rect(fitz.Rect(100, 50, 300, 75))
    page.draw_rect(fitz.Rect(100, 100, 114, 114))
    candidates = forms.detect_fields(doc)
    assert [c["kind"] for c in candidates] == ["text", "checkbox"]
    result = forms.add_detected(doc.tobytes(), candidates)
    with fitz.open(stream=result, filetype="pdf") as edited:
        widgets = list(edited[0].widgets())
        order = [w.xref for w in reversed(widgets)]
        names = [w.field_name for w in reversed(widgets)]
        result = forms.reorder_fields(result, 0, order)
    with fitz.open(stream=result, filetype="pdf") as reordered:
        assert [w.field_name for w in reordered[0].widgets()] == names
