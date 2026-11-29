"""Validate the public qXRR archive structure without interpreting fitted columns."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import re
import zipfile
from pathlib import Path


EXPECTED_SHA256 = "3b760948b8ae9af2d2397ac6ff1e2f46a7bb578ba2e0d140a80462bbd95fe65b"
DATA_MEMBER = re.compile(r"^data\s*-\s*Copy/data(\d+)\.txt$", re.I)


def validate_archive(archive_path: Path, expected_sha256: str | None = EXPECTED_SHA256) -> dict:
    """Check source archive hash, nested curve shape, finite values, and ordered q."""
    raw_archive = archive_path.read_bytes()
    digest = hashlib.sha256(raw_archive).hexdigest()
    if expected_sha256 and digest != expected_sha256:
        raise ValueError(f"Unexpected qXRR archive SHA-256: {digest}")

    with zipfile.ZipFile(io.BytesIO(raw_archive)) as outer:
        nested_names = [name for name in outer.namelist() if name.lower().endswith("/data.zip")]
        if len(nested_names) != 1:
            raise ValueError(f"Expected one nested data.zip, found {len(nested_names)}")
        with zipfile.ZipFile(io.BytesIO(outer.read(nested_names[0]))) as curves:
            members = []
            for name in curves.namelist():
                match = DATA_MEMBER.fullmatch(name)
                if match:
                    members.append((int(match.group(1)), name))
            members.sort()
            if not members:
                raise ValueError("No data####.txt curves were found in the nested archive")

            shapes = set()
            q_min = math.inf
            q_max = -math.inf
            row_count = 0
            for _index, name in members:
                rows = []
                for line_number, line in enumerate(curves.read(name).decode("utf-8").splitlines(), 1):
                    if not line.strip() or line.lstrip().startswith("#"):
                        continue
                    try:
                        row = [float(token) for token in line.split()]
                    except ValueError as exc:
                        raise ValueError(f"Non-numeric data at {name}:{line_number}") from exc
                    if len(row) != 4 or not all(math.isfinite(value) for value in row):
                        raise ValueError(f"Expected four finite values at {name}:{line_number}")
                    rows.append(row)
                if not rows:
                    raise ValueError(f"Empty curve: {name}")
                q_values = [row[0] for row in rows]
                if any(right <= left for left, right in zip(q_values, q_values[1:])):
                    raise ValueError(f"q column is not strictly increasing: {name}")
                shapes.add((len(rows), len(rows[0])))
                row_count += len(rows)
                q_min = min(q_min, q_values[0])
                q_max = max(q_max, q_values[-1])

    if len(shapes) != 1:
        raise ValueError(f"Curve shapes differ across source files: {sorted(shapes)}")
    rows_per_curve, columns_per_row = next(iter(shapes))
    return {
        "dataset_id": "zenodo-14602443-qxrr",
        "source": "https://doi.org/10.5281/zenodo.14602443",
        "license": "CC BY 4.0 (record metadata)",
        "archive_sha256": digest,
        "curve_count": len(members),
        "total_numeric_rows": row_count,
        "rows_per_curve": rows_per_curve,
        "columns_per_row": columns_per_row,
        "column_names": None,
        "q_column_index": 0,
        "q_min_inverse_angstrom": q_min,
        "q_max_inverse_angstrom": q_max,
        "structural_status": "VALID",
        "scientific_validation_status": "NOT_ESTABLISHED",
        "limitations": [
            "Curve columns are retained as source columns and are not assigned physical meanings by this validator.",
            "This checks archive structure and numeric integrity only; it does not assess reflectivity calibration or model accuracy.",
            "The accompanying MLReflect fit arrays are model-derived estimates, not independent thickness ground truth.",
        ],
    }


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=root / "data/validation/downloads/qxrr_spincoating_zenodo_14602443.zip")
    parser.add_argument("--output", type=Path, default=root / "backend/reports/qxrr_dataset_smoke.json")
    args = parser.parse_args()
    report = validate_archive(args.archive)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
