from kontur.prototype_workbook import recache


def test_recache_preserves_formula_attributes_and_never_uses_template_value():
    xml = ('<c r="A1" s="1"><v>5</v></c>'
           '<c r="B2" s="3"><f t="shared" si="1">A1*2</f><v>100</v></c>'
           '<c r="B3" s="3"><f t="shared" si="1"/><v>900</v></c>'
           '<c r="B4" t="str"><f>TEXT(A1)</f><v>old</v></c>')
    result = recache(xml, "План", {"План!B2": 10, "План!B3": None, "План!B4": "a&b"})
    assert result == ('<c r="A1" s="1"><v>5</v></c>'
                      '<c r="B2" s="3"><f t="shared" si="1">A1*2</f><v>10</v></c>'
                      '<c r="B3" s="3"><f t="shared" si="1"/></c>'
                      '<c r="B4" t="str"><f>TEXT(A1)</f><v>a&amp;b</v></c>')
