from __future__ import annotations

from scripts import generate_dataset, run_eval


def test_matches_handles_types():
    assert run_eval.matches("money", "100.00", "100.00")
    assert run_eval.matches("money", "100.00", "100.01")
    assert not run_eval.matches("money", "100.00", "100.02")
    assert run_eval.matches("id", "30-71234568-9", "30712345689")
    assert run_eval.matches("date", "2025-03-12", "2025-03-12")
    assert run_eval.matches("text", "ACME  S.A.", "acme s.a.")
    assert not run_eval.matches("int", 2, 3)


def test_predicted_value_derives_totals():
    data = {
        "taxes": [{"amount": "21.00"}, {"amount": "10.50"}],
        "discounts": [{"amount": "5.00"}],
        "line_items": [{"description": "a"}, {"description": "b"}],
    }
    assert run_eval.predicted_value(data, "tax_total") == 31.50
    assert run_eval.predicted_value(data, "discounts_total") == 5.00
    assert run_eval.predicted_value(data, "line_items_count") == 2
    assert run_eval.predicted_value(None, "tax_total") is None


def test_eval_pipeline_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(
        generate_dataset,
        "VARIANTS",
        {"dev": ["classic_iva21"], "holdout": ["classic_iva21", "missing_total"]},
    )
    dataset = tmp_path / "dataset"
    payload = generate_dataset.generate(dataset, seed=7)
    assert payload["total"] == 3

    report = run_eval.run(
        dataset_dir=dataset,
        split="holdout",
        provider_name="mock",
        model_name=None,
    )
    summary = report["summary"]
    assert summary["documents"] == 2
    assert summary["schema_valid_rate"] == 1.0
    assert summary["field_accuracy"] > 0.9
    assert summary["documents_with_blocking_errors"] == 1  # missing_total
    assert report["documents"]
