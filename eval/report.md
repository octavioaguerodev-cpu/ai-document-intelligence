# Evaluation report

- Generated: `2026-12-02T16:14:55.279236Z`
- Provider: `mock` / `mock-rules-v1`
- Split: **holdout** (12 documents; dataset 40)
- Schema-valid rate: **100.0%**
- Exact field accuracy: **99.3%**
- Fully correct documents: **11/12**
- Hallucination rate (GT null -> value): **0.0%**
- Missing detection rate: **100.0%**
- Documents with blocking errors: **3**
- Clean extractions (no error/warning flags): **8**
- Latency: **16.6 ms avg / 35 ms p95**
- Estimated cost: **$0.000000**

## Per-field results

| Field | Present in GT | Correct | Accuracy | Missing OK | Hallucinated |
|---|---:|---:|---:|---:|---:|
| `supplier_name` | 12 | 12 | 100.0% | 0/0 | 0 |
| `supplier_tax_id` | 12 | 12 | 100.0% | 0/0 | 0 |
| `invoice_number` | 12 | 12 | 100.0% | 0/0 | 0 |
| `invoice_type` | 12 | 12 | 100.0% | 0/0 | 0 |
| `issue_date` | 12 | 12 | 100.0% | 0/0 | 0 |
| `due_date` | 11 | 11 | 100.0% | 1/1 | 0 |
| `currency` | 12 | 12 | 100.0% | 0/0 | 0 |
| `net_amount` | 11 | 11 | 100.0% | 1/1 | 0 |
| `total_amount` | 11 | 10 | 90.9% | 1/1 | 0 |
| `tax_total` | 12 | 12 | 100.0% | 0/0 | 0 |
| `discounts_total` | 12 | 12 | 100.0% | 0/0 | 0 |
| `line_items_count` | 12 | 12 | 100.0% | 0/0 | 0 |

## Representative failures

| Document | Field | Expected | Predicted | Tag |
|---|---|---|---|---|
| holdout/037-unlabeled_total.pdf | `total_amount` | 157421.00 | None | unlabeled_total |

## Limitations

- Synthetic documents only; real invoices include scans, unusual layouts and handwriting.
- The holdout split is small, so each error moves the accuracy by several percentage points.
- Amounts are compared with a 0.01 tolerance; currencies are not converted.
