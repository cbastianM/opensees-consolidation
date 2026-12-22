"""Diagnóstico reproducible de C4, sin modificar cargas ni materiales de P09.

El modo --geostatic-only termina antes de aplicar servicio; no crea resultados
de asentamiento. Sin esa opción se exige completar toda la historia u-p.
"""

from copy import deepcopy
import argparse
import inspect
import json
import time

import numpy as np
import openseespy.opensees as ops

import consolidacion_opensees as consolidation_module
from consolidacion_opensees import OpenSeesConvergenceError, run_consolidation_opensees
from datos_p09 import STRATA


class GeostaticDiagnosticFinished(Exception):
    pass


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--geostatic-only", action="store_true")
    parser.add_argument("--years", type=float, default=1.0)
    parser.add_argument("--steps", type=int, default=100)
    parser.add_argument(
        "--bulk-cs-weight", type=float, default=0.0,
        help="peso diagnóstico de K(CS) al interpolar K de E2 con K(E,nu); 0 conserva E,nu",
    )
    options = parser.parse_args()
    original_analyze = ops.analyze
    original_proposer = consolidation_module.propose_bounding_cam_clay_parameters
    previous_stage = None
    completed_stages = []

    def scaled_bcc_parameters(*args, **kwargs):
        parameters = original_proposer(*args, **kwargs)
        if args and str(args[0].get("name")) == "E2":
            weight = options.bulk_cs_weight
            parameters["bulkMod_kpa"] = (
                (1.0 - weight) * parameters["bulk_from_E_nu_kpa"]
                + weight * parameters["bulk_from_Cs_kpa"]
            )
        return parameters

    consolidation_module.propose_bounding_cam_clay_parameters = scaled_bcc_parameters

    def traced_analyze(*args):
        nonlocal previous_stage
        caller = inspect.currentframe().f_back
        stage_name = caller.f_locals.get("stage_name", "análisis")
        if stage_name != previous_stage:
            if previous_stage is not None:
                completed_stages.append(previous_stage)
            print(f"ETAPA: {stage_name}; t={ops.getTime():.6g}", flush=True)
            previous_stage = stage_name
            if options.geostatic_only and "rampa" in stage_name:
                node_velocities = np.asarray([
                    value for tag in ops.getNodeTags() for value in ops.nodeVel(tag)
                ])
                stresses = np.asarray([
                    value for tag in ops.getEleTags()
                    for value in ops.eleResponse(tag, "material", 9, "stress")
                ])
                if not np.isfinite(node_velocities).all() or not np.isfinite(stresses).all():
                    raise RuntimeError("El estado geostático contiene valores no finitos.")
                model = caller.f_back.f_locals
                print(json.dumps({
                    "caso": "C4", "modo": "solo geostática",
                    "etapas_completadas": completed_stages,
                    "mesh_validation": model["mesh_validation"],
                    "constraints": model["constraint_handler"],
                    "solver": model["linear_solver"],
                    "estado_finito": True,
                    "servicio_aplicado": False,
                    "Si_Sc_St": None,
                }, ensure_ascii=False, indent=2), flush=True)
                raise GeostaticDiagnosticFinished
        result = original_analyze(*args)
        if result != 0:
            print(f"FALLO: analyze={result}; t={ops.getTime():.6g}; paso={args}", flush=True)
        return result

    ops.analyze = traced_analyze
    start = time.perf_counter()
    try:
        result = run_consolidation_opensees(
            width_m=2.8, q_net_kpa=215.8748979591837, embedment_m=1.3,
            strata=deepcopy(STRATA), groundwater_depth_m=4.6,
            gamma_water_kn_m3=9.81, time_years=options.years, drainage="Simple",
            max_element_height_m=2.0, time_steps=options.steps,
        )
        print(json.dumps({
            key: result[key] for key in (
                "Si_UP_mm", "Sc_UP_mm", "St_UP_mm", "max_abs_pore_pressure_kpa", "mesh_validation",
                "constraint_handler", "linear_solver",
            )
        }, ensure_ascii=False, indent=2), flush=True)
        return 0
    except GeostaticDiagnosticFinished:
        return 0
    except OpenSeesConvergenceError as exc:
        print(f"ERROR C4: {exc}", flush=True)
        return 1
    finally:
        ops.analyze = original_analyze
        consolidation_module.propose_bounding_cam_clay_parameters = original_proposer
        print(f"Duración C4: {time.perf_counter() - start:.3f} s", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
