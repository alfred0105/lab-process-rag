from __future__ import annotations

import hashlib
import io
import math
import re
from dataclasses import dataclass

import numpy as np
from PIL import Image
from scipy import ndimage
from scipy.signal import find_peaks
import tifffile


class AnalysisInputError(ValueError):
    """Raised when a file cannot safely be interpreted by a pilot analyzer."""


XRD_AXES = {"2theta_deg", "d_angstrom", "q_angstrom^-1"}


def convert_xrd_axis(values: list[float], source_axis: str, target_axis: str, wavelength_angstrom: float | None = None) -> list[float]:
    """Convert XRD coordinates using Bragg's law; never infer a wavelength.

    `2theta_deg` is the full detector angle. d-spacing is Å and q is Å⁻¹.
    """
    if source_axis not in XRD_AXES or target_axis not in XRD_AXES:
        raise AnalysisInputError("XRD axis must be 2theta_deg, d_angstrom, or q_angstrom^-1.")
    if not all(math.isfinite(value) for value in values):
        raise AnalysisInputError("XRD coordinates must be finite numbers.")
    if source_axis == target_axis:
        return [float(value) for value in values]
    needs_wavelength = source_axis == "2theta_deg" or target_axis == "2theta_deg"
    if needs_wavelength and (wavelength_angstrom is None or not math.isfinite(wavelength_angstrom) or wavelength_angstrom <= 0):
        raise AnalysisInputError("A positive calibrated wavelength in angstroms is required for conversions involving 2theta.")

    def to_q(value: float) -> float:
        if source_axis == "q_angstrom^-1":
            if value <= 0: raise AnalysisInputError("q must be greater than zero to convert to d-spacing.")
            return value
        if source_axis == "d_angstrom":
            if value <= 0: raise AnalysisInputError("d-spacing must be greater than zero.")
            return 2 * math.pi / value
        if not 0 < value < 180: raise AnalysisInputError("2theta must be strictly between 0 and 180 degrees.")
        return 4 * math.pi * math.sin(math.radians(value / 2)) / float(wavelength_angstrom)

    output: list[float] = []
    for value in values:
        q = to_q(float(value))
        if target_axis == "q_angstrom^-1":
            converted = q
        elif target_axis == "d_angstrom":
            converted = 2 * math.pi / q
        else:
            argument = q * float(wavelength_angstrom) / (4 * math.pi)
            if not 0 < argument < 1:
                raise AnalysisInputError("Converted coordinate is outside the physical inverse-Bragg domain (0 < sin(theta) < 1).")
            converted = math.degrees(2 * math.asin(argument))
        if not math.isfinite(converted) or converted <= 0:
            raise AnalysisInputError("XRD conversion produced a non-physical coordinate.")
        output.append(converted)
    return output


def convert_xrd_result_axis(result: dict, source_axis: str, target_axis: str, wavelength_angstrom: float | None = None) -> dict:
    """Return an axis-converted copy of a peak/curve result, preserving input."""
    if result.get("x_unit") != source_axis:
        raise AnalysisInputError("Declared source axis does not match the saved XRD result.")
    converted = dict(result)
    for collection_name in ("pattern_preview", "observed_peaks"):
        collection = result.get(collection_name)
        if collection is not None:
            xs = convert_xrd_axis([float(item["x"]) for item in collection], source_axis, target_axis, wavelength_angstrom)
            converted[collection_name] = sorted(
                [{**item, "x": x} for item, x in zip(collection, xs)], key=lambda item: item["x"]
            )
    converted["x_unit"] = target_axis
    converted["axis_conversion"] = {"source_axis": source_axis, "target_axis": target_axis,
        "wavelength_angstrom": wavelength_angstrom if source_axis != target_axis and "2theta_deg" in {source_axis, target_axis} else None,
        "equations": "q=4πsin(θ)/λ; d=λ/(2sin(θ)); q=2π/d; θ=(2θ)/2"}
    return converted


@dataclass(frozen=True)
class AnalysisOutput:
    tool_id: str
    result: dict
    artifact: bytes | None = None
    artifact_extension: str | None = None


def analyze_xrd(data: bytes, filename: str, x_unit: str = "2theta_deg") -> AnalysisOutput:
    """Report measured local maxima only; this does not identify phases."""
    rows: list[tuple[float, float]] = []
    for line in data.decode("utf-8-sig", errors="replace").splitlines():
        cleaned = line.strip()
        if not cleaned or cleaned.startswith(("#", "!", ";")):
            continue
        fields = re.split(r"[,;\s]+", cleaned)
        try:
            x, y = float(fields[0]), float(fields[1])
        except (ValueError, IndexError):
            continue  # common column headers are ignored
        if not math.isfinite(x) or not math.isfinite(y):
            raise AnalysisInputError("XRD pattern contains a non-finite numeric coordinate or intensity.")
        rows.append((x, y))
    if len(rows) < 5:
        raise AnalysisInputError("XRD input needs at least five numeric x/intensity rows.")
    values = np.asarray(rows, dtype=float)
    order = np.argsort(values[:, 0], kind="stable")
    x, y = values[order, 0], values[order, 1]
    if np.any(np.diff(x) <= 0):
        raise AnalysisInputError("XRD x positions must be unique and increasing.")
    detection_signal = ndimage.gaussian_filter1d(y, sigma=0.8, mode="nearest")
    dynamic_range = float(np.ptp(detection_signal))
    threshold = float(np.min(detection_signal) + 0.05 * dynamic_range)
    peaks, _properties = find_peaks(
        detection_signal,
        height=threshold,
        prominence=max(dynamic_range * 0.02, np.finfo(float).eps),
        distance=3,
    )
    peaks = [int(index) for index in peaks]
    max_intensity = float(np.max(y))
    # Keep a bounded, deterministic preview of the measured curve for the UI.
    # Always retain detected peak samples even when a long scan is decimated.
    preview_limit = 1200
    stride = max(1, math.ceil(len(x) / preview_limit))
    preview_indices = set(range(0, len(x), stride)) | set(peaks)
    preview_indices.add(len(x) - 1)
    return AnalysisOutput("xrd.local_peaks.v1", {
        "analysis_kind": "observed_pattern_features",
        "filename": filename,
        "point_count": int(len(x)),
        "x_unit": x_unit,
        "intensity_unit": "instrument_reported",
        "baseline_min": float(np.min(y)),
        "intensity_max": max_intensity,
        "pattern_preview": [
            {"x": float(x[i]), "intensity": float(y[i])}
            for i in sorted(preview_indices)
        ],
        "observed_peaks": [
            {"x": float(x[i]), "intensity": float(y[i]), "relative_intensity_percent": float(y[i] / max_intensity * 100) if max_intensity else 0.0}
            for i in peaks[:200]
        ],
        "interpretation_limit": "Observed local maxima only. No phase identification, lattice refinement, or causal conclusion was performed.",
        "review_required": True,
    })


def _parse_numeric_grid(data: bytes, filename: str) -> np.ndarray:
    # AFM 원본 float TIFF는 영상 밝기로 바꾸면 높이 데이터가 손실된다.
    # 수치 배열로 직접 읽어 높이 단위와 실수 정밀도를 그대로 유지한다.
    if filename.lower().endswith((".tif", ".tiff")):
        try:
            grid = tifffile.imread(io.BytesIO(data))
        except (tifffile.TiffFileError, ValueError, OSError) as exc:
            raise AnalysisInputError("AFM TIFF height map could not be read as a numeric array.") from exc
        if grid.ndim != 2 or grid.dtype.kind not in "fiu":
            raise AnalysisInputError("AFM TIFF must be a single two-dimensional numeric height map.")
        if grid.shape[0] < 3 or grid.shape[1] < 3:
            raise AnalysisInputError("AFM height grid must be at least 3×3 values.")
        grid = np.asarray(grid, dtype=np.float64)
        if not np.isfinite(grid).all():
            raise AnalysisInputError("AFM height map contains non-finite values.")
        return grid

    rows: list[list[float]] = []
    for line in data.decode("utf-8-sig", errors="replace").splitlines():
        cleaned = line.strip()
        if not cleaned or cleaned.startswith(("#", "!", ";")):
            continue
        fields = re.split(r"[,;\s]+", cleaned)
        try:
            row = [float(value) for value in fields if value]
        except ValueError:
            continue
        if row:
            rows.append(row)
    if len(rows) < 3 or len({len(row) for row in rows}) != 1 or len(rows[0]) < 3:
        raise AnalysisInputError("AFM input must contain a rectangular numeric height grid of at least 3×3 values.")
    grid = np.asarray(rows, dtype=float)
    if not np.isfinite(grid).all():
        raise AnalysisInputError("AFM height grid contains non-finite values.")
    return grid


def analyze_afm(data: bytes, filename: str, height_unit: str = "nm") -> AnalysisOutput:
    """Plane-level an AFM height grid, then compute standard descriptive roughness."""
    grid = _parse_numeric_grid(data, filename)
    height, width = grid.shape
    if height < 3 or width < 3:
        raise AnalysisInputError("AFM height grid must be at least 3×3 values.")
    # 규칙 격자의 x·y·상수 항은 중심 좌표에서 서로 직교한다.
    # (픽셀 수×3) 회귀 행렬 대신 축 평균과 1D 내적으로 기울기를 구해
    # 대형 AFM 이미지에서 수백 MB까지 커질 수 있는 임시 행렬을 피한다.
    x_centered = np.arange(width, dtype=np.float64) - (width - 1) / 2
    y_centered = np.arange(height, dtype=np.float64) - (height - 1) / 2
    mean_height = float(grid.mean())
    slope_x = float(np.dot(x_centered, grid.mean(axis=0) - mean_height) / np.dot(x_centered, x_centered))
    slope_y = float(np.dot(y_centered, grid.mean(axis=1) - mean_height) / np.dot(y_centered, y_centered))
    leveled = np.array(grid, dtype=np.float64, copy=True)
    leveled -= mean_height
    leveled -= slope_x * x_centered[None, :]
    leveled -= slope_y * y_centered[:, None]
    centered = leveled - float(leveled.mean())
    return AnalysisOutput("afm.plane_level_roughness.v1", {
        "analysis_kind": "surface_topography_metrics",
        "filename": filename,
        "grid_shape_px": {"rows": int(height), "columns": int(width)},
        "input_format": "float_or_numeric_tiff" if filename.lower().endswith((".tif", ".tiff")) else "delimited_numeric_grid",
        "height_unit": height_unit,
        "leveling": "least_squares_plane",
        "Sa": float(np.mean(np.abs(centered))),
        "Sq": float(np.sqrt(np.mean(centered ** 2))),
        "Sz": float(np.max(leveled) - np.min(leveled)),
        "height_min_leveled": float(np.min(leveled)),
        "height_max_leveled": float(np.max(leveled)),
        "interpretation_limit": "Metrics are computed from the supplied height grid after plane leveling; calibration and scan-line artifact review remain necessary.",
        "review_required": True,
    })


def _otsu_threshold(values: np.ndarray) -> int:
    histogram = np.bincount(values.ravel(), minlength=256).astype(float)
    probability = histogram / histogram.sum()
    centers = np.arange(256, dtype=float)
    weight_background = np.cumsum(probability)
    mean_background = np.cumsum(probability * centers)
    total_mean = mean_background[-1]
    denominator = weight_background * (1.0 - weight_background)
    score = np.zeros(256, dtype=float)
    valid = denominator > 0
    score[valid] = (total_mean * weight_background[valid] - mean_background[valid]) ** 2 / denominator[valid]
    return int(np.argmax(score))


def analyze_microscopy(data: bytes, filename: str, pixel_size_nm: float, foreground: str = "bright") -> AnalysisOutput:
    """Create an Otsu mask and component measurements for review, not a trained scientific model."""
    if not math.isfinite(pixel_size_nm) or pixel_size_nm <= 0:
        raise AnalysisInputError("Pixel size must be a finite number greater than zero.")
    if foreground not in {"bright", "dark"}:
        raise AnalysisInputError("Foreground must be 'bright' or 'dark'.")
    try:
        source_image = Image.open(io.BytesIO(data))
    except Exception as exc:
        raise AnalysisInputError("Microscopy pilot accepts readable PNG, JPEG, or TIFF images.") from exc
    if getattr(source_image, "n_frames", 1) != 1:
        raise AnalysisInputError("This pilot accepts one SEM/TEM image plane per file; multi-frame image stacks need a format-specific adapter.")
    if source_image.width < 8 or source_image.height < 8 or source_image.width * source_image.height > 16_000_000:
        raise AnalysisInputError("Image dimensions must be at least 8×8 and no more than 16 million pixels.")
    image = source_image.convert("L")
    gray = np.asarray(image, dtype=np.uint8)
    threshold = _otsu_threshold(gray)
    # A constant-intensity image has no separable foreground/background. The
    # Otsu score is undefined in this degenerate case; treating every pixel as
    # foreground would fabricate one enormous object.
    if int(gray.max()) == int(gray.min()):
        mask = np.zeros_like(gray, dtype=bool)
    else:
        mask = gray > threshold if foreground == "bright" else gray <= threshold
    labels, count = ndimage.label(mask, structure=np.ones((3, 3), dtype=int))
    sizes = np.bincount(labels.ravel())[1:]
    sizes = sizes[sizes >= 3]  # omit tiny isolated sensor/noise specks from the preview summary
    component_count = int(len(sizes))
    mask_image = Image.fromarray((mask.astype(np.uint8) * 255), mode="L")
    output = io.BytesIO()
    mask_image.save(output, format="PNG")
    size_nm2 = sizes.astype(float) * pixel_size_nm ** 2
    return AnalysisOutput("microscopy.otsu_components.v1", {
        "analysis_kind": "exploratory_binary_segmentation",
        "filename": filename,
        "image_size_px": {"width": int(image.width), "height": int(image.height)},
        "pixel_size_nm": float(pixel_size_nm),
        "threshold_method": "Otsu global threshold",
        "threshold_gray_0_255": threshold,
        "foreground": foreground,
        "component_count": component_count,
        "component_area_nm2_mean": float(np.mean(size_nm2)) if component_count else None,
        "component_area_nm2_median": float(np.median(size_nm2)) if component_count else None,
        "component_area_nm2_min": float(np.min(size_nm2)) if component_count else None,
        "component_area_nm2_max": float(np.max(size_nm2)) if component_count else None,
        "mask_url": None,
        "interpretation_limit": "Exploratory global-threshold mask, not a trained SEM/TEM model. Overlap, charging, scale calibration, and domain-specific morphology can invalidate particle counts and areas.",
        "review_required": True,
    }, output.getvalue(), "png")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def analyze(modality: str, data: bytes, filename: str, *, xrd_x_unit: str = "2theta_deg", afm_height_unit: str = "nm", pixel_size_nm: float = 1.0, foreground: str = "bright") -> AnalysisOutput:
    normalized = modality.strip().lower()
    suffix = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if normalized == "xrd":
        if suffix not in {"xy", "xye", "csv", "txt", "dat"}:
            raise AnalysisInputError("XRD pilot accepts .xy, .xye, .csv, .txt, or .dat numeric patterns.")
        return analyze_xrd(data, filename, xrd_x_unit)
    if normalized == "afm":
        if suffix not in {"csv", "txt", "dat", "tif", "tiff"}:
            raise AnalysisInputError("AFM accepts rectangular .csv/.txt/.dat grids or single-plane numeric .tif/.tiff height maps.")
        return analyze_afm(data, filename, afm_height_unit)
    if normalized in {"sem", "tem"}:
        if suffix not in {"png", "jpg", "jpeg", "tif", "tiff"}:
            raise AnalysisInputError("SEM/TEM pilot accepts .png, .jpg, .jpeg, .tif, or .tiff raster images.")
        return analyze_microscopy(data, filename, pixel_size_nm, foreground)
    raise AnalysisInputError("Modality must be one of xrd, afm, sem, or tem.")
