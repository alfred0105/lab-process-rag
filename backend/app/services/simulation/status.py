"""Report installed local simulation capabilities without claiming a run occurred."""

import os

from app.services.simulation.openfoam_runner import probe_openfoam_installation


def simulation_runtime_status() -> dict:
    try:
        from phreeqpython import PhreeqPython  # noqa: F401

        phreeqc_installed = True
    except ImportError:
        phreeqc_installed = False

    instance = os.getenv("OPENFOAM_MULTIPASS_INSTANCE", "lab-rag-openfoam").strip()
    openfoam = probe_openfoam_installation(instance)
    return {
        "phreeqc_installed": phreeqc_installed,
        "aqueous_equilibrium": phreeqc_installed,
        "openfoam_installed": openfoam["installed"],
        "openfoam_version": openfoam["version"],
        "openfoam_instance": instance if openfoam["installed"] else None,
        "openfoam_template_available": openfoam["template_available"],
        # This legacy field means a template exists, not that a case ran.
        "openfoam_mixer_tutorial_verified": openfoam["template_available"],
        "source": "local Python environment",
    }
