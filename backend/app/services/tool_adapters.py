"""Allowlisted adapters for deterministic scientific tools already in the app."""
from __future__ import annotations

import math
from typing import Any, Callable, Protocol

from app.schemas.core import AqueousEquilibriumRequest, AqueousSweepRequest
from app.services.material_analysis.service import AnalysisInputError, analyze as analyze_material
from app.services.simulation.phreeqc import (calculate_aqueous_equilibrium,
    run_usgs_example_2_gypsum_reference, sweep_aqueous_equilibrium)
from app.services.simulation.film_postprocess import simulate_film_drying, simulate_thermal_cycle
from app.services.simulation.spin_coating import estimate_spin_coated_film
from app.services.simulation.solution_properties import estimate_solvent_matrix_properties
from app.services.simulation.magnetic_stirring import characterize_magnetic_stirring
from app.services.simulation.hydrothermal import calculate_hydrothermal_water_state
from app.services.tool_registry import ResultValidator, ToolRegistry


class ToolAdapter(Protocol):
    tool_id: str
    def validate_inputs(self, inputs: dict) -> Any: ...
    def prepare(self, validated: Any) -> Any: ...
    def execute(self, prepared: Any) -> Any: ...
    def validate_outputs(self, output: Any) -> dict: ...
    def persist(self, output: Any, callback: Callable[[Any], Any]) -> Any: ...


class MaterialAnalysisAdapter:
    """Adapter for the existing XRD, AFM and SEM/TEM deterministic engine."""
    def validate_inputs(self, inputs: dict) -> dict:
        data=inputs.get("data")
        modality=str(inputs.get("modality","")).strip().lower()
        filename=str(inputs.get("filename", "upload"))
        if not isinstance(data,bytes) or not data:
            raise AnalysisInputError("Measurement file is empty or missing.")
        if len(data)>25*1024*1024:
            raise AnalysisInputError("Analysis files are limited to 25 MiB in this pilot.")
        if modality not in {"xrd","afm","sem","tem"}:
            raise AnalysisInputError("Modality must be one of xrd, afm, sem, or tem.")
        x_unit=inputs.get("xrd_x_unit","2theta_deg")
        height_unit=inputs.get("afm_height_unit","nm")
        pixel=inputs.get("pixel_size_nm",1.0)
        foreground=inputs.get("foreground","bright")
        if x_unit not in {"2theta_deg","d_angstrom","q_angstrom^-1"}:
            raise AnalysisInputError("XRD axis must be declared as 2theta_deg, d_angstrom, or q_angstrom^-1.")
        if height_unit not in {"nm","um","angstrom","m"}:
            raise AnalysisInputError("AFM height unit must be nm, um, angstrom, or m.")
        if isinstance(pixel,bool) or not isinstance(pixel,(int,float)) or not math.isfinite(float(pixel)) or not 0<float(pixel)<=100000:
            raise AnalysisInputError("Pixel calibration must be finite, greater than zero, and no more than 100000 nm per pixel.")
        if foreground not in {"bright","dark"}:
            raise AnalysisInputError("Foreground must be bright or dark.")
        return {**inputs,"data":data,"modality":modality,"filename":filename,"xrd_x_unit":x_unit,
            "afm_height_unit":height_unit,"pixel_size_nm":float(pixel),"foreground":foreground}

    def prepare(self, validated: dict) -> dict:
        return validated

    def execute(self, prepared: dict):
        return analyze_material(prepared["modality"],prepared["data"],prepared["filename"],
            xrd_x_unit=prepared["xrd_x_unit"],afm_height_unit=prepared["afm_height_unit"],
            pixel_size_nm=prepared["pixel_size_nm"],foreground=prepared["foreground"])

    def validate_outputs(self, output) -> dict:
        tool=ToolRegistry().get(output.tool_id)
        return ResultValidator.validate(tool,output.result) if tool else {"valid":False,"reason":"tool_not_registered"}

    def persist(self, output, callback: Callable[[Any], Any]):
        return callback(output)


class PHREEQCAdapter:
    def __init__(self, *, sweep: bool=False):
        self.sweep=sweep
        self.tool_id="phreeqc.aqueous_sweep.v1" if sweep else "phreeqc.aqueous_equilibrium.v1"

    def validate_inputs(self, inputs: dict) -> dict:
        model=AqueousSweepRequest.model_validate(inputs) if self.sweep else AqueousEquilibriumRequest.model_validate(inputs)
        values=model.model_dump()
        if any(not math.isfinite(float(value)) for value in values.get("totals_molal",{}).values()):
            raise ValueError("Concentration inputs must all be finite numbers.")
        if self.sweep:
            values.pop("pH",None)
            if values["pH_min"]>=values["pH_max"]:
                raise ValueError("pH sweep minimum must be lower than its maximum.")
        return values

    def prepare(self, validated: dict) -> dict:
        return validated

    def execute(self, prepared: dict) -> dict:
        fn=sweep_aqueous_equilibrium if self.sweep else calculate_aqueous_equilibrium
        return fn(**prepared)

    def execute_official_reference(self, reference_id: str) -> dict:
        """Run an allowlisted official golden case through this PHREEQC adapter."""
        if reference_id != "usgs_example_2_gypsum_anhydrite_25c":
            raise ValueError("Unsupported PHREEQC reference case.")
        if self.sweep:
            raise ValueError("Official batch-reaction reference is not a pH sweep.")
        return run_usgs_example_2_gypsum_reference()

    def validate_outputs(self, output: Any) -> dict:
        tool=ToolRegistry().get(self.tool_id)
        return ResultValidator.validate(tool,output) if tool else {"valid":False,"reason":"tool_not_registered"}

    def persist(self, output: dict, callback: Callable[[dict], Any]):
        return callback(output)


class ProcessSimulationAdapter:
    """Explicit-input adapters for linked coating and hydrothermal models."""
    REQUIRED = {
        "coating.solvent.matrix.v1": {"temperature_c"},
        "mixing.magnetic_stir_bar.v1": {"bar_length_mm", "bar_diameter_mm", "rpm", "liquid_density_kg_m3", "dynamic_viscosity_pa_s"},
        "coating.spin.ebp.v1": {"substrate_length_mm", "substrate_width_mm", "dispensed_volume_ml", "density_kg_m3", "dynamic_viscosity_pa_s", "coating_cycles", "spin_program"},
        "coating.drying.solvent.v1": {"wet_thickness_um", "solids_volume_fraction", "solid_molar_volume_m3_mol", "solvents", "temperature_c", "mass_transfer_m_s", "duration_s"},
        "coating.thermal.profile.v1": {"ambient_temperature_c", "anneal_temperature_c", "ramp_rate_c_min", "hold_time_min"},
        "hydrothermal.water_state.v1": {"temperature_c", "hold_time_h"},
    }

    def __init__(self, tool_id: str):
        if tool_id not in self.REQUIRED:
            raise ValueError("process_simulation_tool_not_supported")
        self.tool_id = tool_id

    def validate_inputs(self, inputs: dict) -> dict:
        if not isinstance(inputs, dict):
            raise ValueError("simulation_inputs_must_be_object")
        missing = self.REQUIRED[self.tool_id] - inputs.keys()
        if missing:
            raise ValueError("missing_simulation_inputs:" + ",".join(sorted(missing)))
        if self.tool_id == "coating.spin.ebp.v1":
            if isinstance(inputs["coating_cycles"], bool) or not isinstance(inputs["coating_cycles"], int):
                raise ValueError("coating_cycles_must_be_integer")
            if not isinstance(inputs["spin_program"], list) or not inputs["spin_program"]:
                raise ValueError("spin_program_required")
        numeric = [value for key, value in inputs.items() if key not in {"spin_program", "solvents", "substrate_material", "coating_material", "materials"}]
        if self.tool_id == "hydrothermal.water_state.v1":
            numeric = [inputs[key] for key in self.REQUIRED[self.tool_id]]
            if inputs.get("fill_fraction") is not None:
                numeric.append(inputs["fill_fraction"])
        if self.tool_id in {"coating.spin.ebp.v1", "mixing.magnetic_stir_bar.v1"}:
            numeric = [value for key, value in inputs.items() if key not in {"spin_program", "solvents", "substrate_material", "coating_material", "materials"}
                and not (key in {"density_kg_m3", "liquid_density_kg_m3", "dynamic_viscosity_pa_s"} and isinstance(value, dict) and "$ref" in value)]
        if self.tool_id == "coating.drying.solvent.v1" and isinstance(inputs.get("wet_thickness_um"),dict) and "$ref" in inputs["wet_thickness_um"]:
            numeric.remove(inputs["wet_thickness_um"])
        if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) for value in numeric):
            raise ValueError("simulation_numeric_inputs_must_be_finite")
        return dict(inputs)

    def prepare(self, validated: dict) -> dict:
        return validated

    def execute(self, prepared: dict) -> dict:
        if self.tool_id == "coating.solvent.matrix.v1":
            estimate = estimate_solvent_matrix_properties(prepared["materials"], prepared["temperature_c"])
            if estimate is None:
                raise ValueError("recorded_materials_do_not_support_solvent_matrix_estimate")
            return {"properties": {key: estimate[key] for key in ("density_kg_m3", "dynamic_viscosity_pa_s")},
                "model": estimate, "source_type": "MODEL_ESTIMATE"}
        if self.tool_id == "hydrothermal.water_state.v1":
            return calculate_hydrothermal_water_state(**prepared)
        functions = {
            "mixing.magnetic_stir_bar.v1": characterize_magnetic_stirring,
            "coating.spin.ebp.v1": estimate_spin_coated_film,
            "coating.drying.solvent.v1": simulate_film_drying,
            "coating.thermal.profile.v1": simulate_thermal_cycle,
        }
        return functions[self.tool_id](**prepared)

    def validate_outputs(self, output: dict) -> dict:
        tool = ToolRegistry().get(self.tool_id)
        return ResultValidator.validate(tool, output) if tool else {"valid": False, "reason": "tool_not_registered"}

    def persist(self, output: dict, callback: Callable[[dict], Any]):
        return callback(output)
