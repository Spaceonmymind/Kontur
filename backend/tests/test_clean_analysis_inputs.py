from kontur.project_analysis import evidence


def test_analysis_limits_user_evidence_to_current_scope_and_explicit_origins():
    inputs = evidence(dict(
        source_scenario="current", description="Synthetic", version_number=1,
        answers={"data": {}}, documents=[], research=[], calculations=[],
        drafts=[dict(scope="prototype:current", data={"a": 1, "b": 2, "c": 3, "d": 4}),
                dict(scope="prototype-origin:current", data={
                    "a": dict(source="manual"), "b": dict(source="confirmed_ai"),
                    "c": dict(source="excel", locked=True), "d": dict(source="manual", test_fixture=True)}),
                dict(scope="prototype:other", data={"a": 900})]))
    assert [i["text"] for i in inputs["items"] if i["id"] == "confirmed_inputs"] == ["a = 1; b = 2"]
