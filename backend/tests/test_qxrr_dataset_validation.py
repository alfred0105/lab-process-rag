from __future__ import annotations

import hashlib
import io
import zipfile

import pytest

from scripts.validate_qxrr_archive import validate_archive


def _write_nested_archive(path, curves):
    nested_buffer = io.BytesIO()
    with zipfile.ZipFile(nested_buffer, "w") as nested:
        for name, body in curves.items():
            nested.writestr(name, body)
    with zipfile.ZipFile(path, "w") as outer:
        outer.writestr("Spincoating/data.zip", nested_buffer.getvalue())


def test_qxrr_validator_checks_numeric_curves_without_naming_columns(tmp_path):
    archive = tmp_path / "small-qxrr.zip"
    _write_nested_archive(archive, {
        "data - Copy/data10.txt": "0.1 0.5 2.0 3.0\n0.2 0.4 2.0 3.0\n",
        "data - Copy/data5.txt": "0.05 0.6 1.0 4.0\n0.15 0.3 1.0 4.0\n",
    })

    report = validate_archive(archive, hashlib.sha256(archive.read_bytes()).hexdigest())

    assert report["curve_count"] == 2
    assert report["total_numeric_rows"] == 4
    assert report["rows_per_curve"] == 2
    assert report["columns_per_row"] == 4
    assert report["column_names"] is None
    assert report["q_min_inverse_angstrom"] == 0.05
    assert report["q_max_inverse_angstrom"] == 0.2
    assert report["scientific_validation_status"] == "NOT_ESTABLISHED"


@pytest.mark.parametrize("body", [
    "0.1 0.5 nan 3.0\n0.2 0.4 2.0 3.0\n",
    "0.2 0.5 2.0 3.0\n0.1 0.4 2.0 3.0\n",
    "0.1 0.5 2.0\n0.2 0.4 2.0\n",
])
def test_qxrr_validator_rejects_nonfinite_or_malformed_curves(tmp_path, body):
    archive = tmp_path / "invalid-qxrr.zip"
    _write_nested_archive(archive, {"data - Copy/data1.txt": body})

    with pytest.raises(ValueError):
        validate_archive(archive, hashlib.sha256(archive.read_bytes()).hexdigest())
