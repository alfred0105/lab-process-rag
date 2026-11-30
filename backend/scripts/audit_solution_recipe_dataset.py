"""Audit provenance and field coverage in the acquired synthesis recipe corpus."""
from __future__ import annotations

import collections
import hashlib
import json
import statistics
from pathlib import Path

import orjson

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "data/validation/downloads/solution_synthesis_recipes.json"
REPORT = ROOT / "backend/reports/solution_recipe_dataset_audit.json"
EXPECTED_SHA256 = "0f6df92072c4529388a6a904bee2c7563886dede9f8739f12a81d00b8b2958a3"


def main() -> None:
    if not SOURCE.is_file():
        raise FileNotFoundError(f"Recipe corpus not found: {SOURCE}")
    payload = SOURCE.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    if digest != EXPECTED_SHA256:
        raise ValueError("Recipe corpus checksum does not match the registered source file.")
    records = orjson.loads(payload)

    missing = collections.Counter()
    process_types = collections.Counter()
    operation_types = collections.Counter()
    condition_values = collections.Counter()
    rows_by_doi = collections.Counter()
    row_fingerprints = collections.Counter()
    paragraph_lengths: list[int] = []
    operation_count = 0
    truncated_paragraphs = 0

    for row in records:
        doi = str(row.get("doi") or "").strip().lower()
        if doi:
            rows_by_doi[doi] += 1
        missing["doi"] += not bool(doi)
        missing["target_formula"] += not bool((row.get("target") or {}).get("material_formula"))
        missing["reaction_string"] += not bool(row.get("reaction_string"))
        missing["precursors"] += not bool(row.get("precursors"))
        missing["quantities"] += not bool(row.get("quantities"))
        missing["solvents"] += not bool(row.get("solvents_string"))
        missing["operations"] += not bool(row.get("operations"))
        process_types[row.get("type") or "<missing>"] += 1

        paragraph = row.get("paragraph_string") or ""
        paragraph_lengths.append(len(paragraph))
        truncated_paragraphs += "<...>" in paragraph

        formula = (row.get("target") or {}).get("material_formula")
        row_fingerprints[(doi, row.get("reaction_string"), formula)] += 1
        for operation in row.get("operations") or []:
            operation_count += 1
            operation_types[operation.get("type") or "<missing>"] += 1
            for field, value in (operation.get("conditions") or {}).items():
                if value not in (None, [], {}):
                    condition_values[field] += 1

    lengths = sorted(paragraph_lengths)
    count = len(records)
    report = {
        "dataset": "Solution-based inorganic synthesis recipes",
        "source_path": "data/validation/downloads/solution_synthesis_recipes.json",
        "source_bytes": len(payload),
        "source_sha256": digest,
        "record_count": count,
        "unique_doi_count": len(rows_by_doi),
        "doi_grouping": {
            "records_missing_doi": missing["doi"],
            "single_record_doi_groups": sum(value == 1 for value in rows_by_doi.values()),
            "multi_record_doi_groups": sum(value > 1 for value in rows_by_doi.values()),
            "maximum_records_per_doi": max(rows_by_doi.values(), default=0),
        },
        "process_type_counts": dict(process_types),
        "missing_record_fields": {
            field: {"count": amount, "fraction": round(amount / count, 6) if count else 0.0}
            for field, amount in missing.items()
        },
        "paragraph_text": {
            "truncated_marker_records": truncated_paragraphs,
            "length_min_median_p95_max": [
                min(lengths) if lengths else 0,
                statistics.median(lengths) if lengths else 0,
                lengths[int(0.95 * (len(lengths) - 1))] if lengths else 0,
                max(lengths) if lengths else 0,
            ],
        },
        "operations": {
            "total": operation_count,
            "types": dict(operation_types),
            "nonempty_condition_field_counts": dict(condition_values),
        },
        "doi_reaction_formula_collision_rows": sum(value - 1 for value in row_fingerprints.values() if value > 1),
        "interpretation": [
            "Structured extracted recipe records can support schema/unit normalization and DOI-grouped splits.",
            "paragraph_string is visibly truncated in every record and must not be indexed or cited as complete source evidence.",
            "Missing quantities, solvents, operations, or conditions remain unknown; do not fill them from neighboring records.",
            "Repeated DOI/reaction/formula tuples are review candidates, not proven duplicates; compare full factors before any deduplication.",
            "The corpus has no measured outcome labels and does not validate yield, product morphology, or causal recommendations.",
        ],
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
