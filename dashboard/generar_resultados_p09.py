"""Genera el conjunto reproducible de resultados OpenSees u-p del taller P09.

Las zapatas se dimensionan una sola vez con la referencia independiente de
Terzaghi. Cada resultado de asentamiento OpenSees procede de su corrida u-p.
El archivo JSON se actualiza conforme termina cada zapata.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import math
import sys

import numpy as np

from asentamientos import (
    consolidation_settlement, consolidation_time_history, footing_pressure,
    immediate_settlement_classic, matched_classical_settlements,
)
from datos_p09 import COLUMNS, CRITERIA, PROJECT, STRATA
from opensees_runtime import run_opensees_isolated
from predimensionamiento_clasico import size_square_footing_terzaghi
from ensayos_sinteticos import SYNTHETIC_BCC_TESTS


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "resultados_p09.json"
DF_M = 1.30
NF_M = float(PROJECT["groundwater_depth_m"])
EVALUATION_TIMES_YEARS = [1.0, 5.0, 10.0, 20.0]
TIME_YEARS = max(EVALUATION_TIMES_YEARS)
DRAINAGE = "Simple"
TIME_STEPS = 2000
# These two cases already required 4000 steps in the saved converged set.
CASE_TIME_STEPS = {"C1": 4000, "C4": 4000}
MAX_ELEMENT_HEIGHT_M = 2.0
INCLUDE_DEEPER_CLASSIC = True
DOMAIN_WIDTH_FACTOR = 6.0
MAX_WORKERS = 4
MODEL_REVISION = "up-bcc-multihorizon-1-5-10-20y-v40"


def clean(value):
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def compact_history(history: list[dict], max_points: int = 101) -> list[dict]:
    """Keep a representative logarithmic-time curve in the published JSON."""
    if len(history) <= max_points:
        return clean(history)
    indexes = {round(i * (len(history) - 1) / (max_points - 1)) for i in range(max_points)}
    # Reporting values are native OpenSees steps, kept even when reducing the
    # plotting history. Never interpolate them from the compact curve.
    indexes.update(i for i, point in enumerate(history) if any(
        math.isclose(float(point["time_years"]), t, rel_tol=1e-12, abs_tol=1e-12)
        for t in EVALUATION_TIMES_YEARS
    ))
    indexes = sorted(indexes)
    return clean([history[index] for index in indexes])


def compact_completed_stages(stages: list[str]) -> list[str]:
    summary = []
    for stage in stages:
        if "consolidacion u-p a t=" in stage:
            label = "consolidación transitoria u-p"
        elif "rampa de carga" in stage:
            label = "rampa de carga de servicio u-p"
        else:
            label = stage
        if label not in summary:
            summary.append(label)
    return summary


def consolidation_comparison(op_sc: float, classic_sc: float, years: float) -> dict:
    difference = op_sc - classic_sc
    return {
        "classic_Sc_mm": classic_sc,
        "absolute_error_mm": abs(difference),
        "signed_error_mm": difference,
        "relative_error_percent": abs(difference) / abs(classic_sc) * 100.0 if abs(classic_sc) > 1e-12 else None,
        "comparison_basis": f"Consolidación OpenSees y clásica a {years:g} años; métodos independientes.",
    }


def settlement_comparison(opensees_mm: float, classic_mm: float) -> dict:
    difference = opensees_mm - classic_mm
    return {
        "opensees_mm": opensees_mm, "classic_mm": classic_mm,
        "absolute_error_mm": abs(difference), "signed_error_mm": difference,
        "relative_error_percent": abs(difference) / abs(classic_mm) * 100.0 if abs(classic_mm) > 1e-12 else None,
    }


def comparison_methodology() -> dict:
    return {
        "classical_reference": "Referencia clásica independiente de inmediato elástico, consolidación primaria y total; geometría 2D, presión, perfil, nivel freático, permeabilidad y bordes de flujo alineados con la corrida OpenSees.",
        "classical_immediate": "Boussinesq para franja infinita 2D. La deformación inmediata se integra bajo el ancho B con el módulo confinado (K+4G/3) de BoundingCamClay o el módulo confinado E-nu del material elástico OpenSees.",
        "classical_consolidation": "Columna 1D estratificada con difusión por volúmenes finitos; la permeabilidad y el almacenamiento linealizado usan los parámetros de los materiales de la corrida. Presión excedente nula en el nivel freático; fondo impermeable en drenaje simple o drenante en doble. La compresión clásica conserva Cc/Cs, e0 y OCR.",
        "classical_time_solution": "Difusión 1D estratificada por volúmenes finitos. cv equivalente se deriva de la k y del módulo confinado linealizado de los materiales OpenSees; presión excedente nula al nivel freático y mismas condiciones hidráulicas en la base.",
        "classical_total": "Suma exclusivamente el inmediato clásico y la consolidación clásica al mismo tiempo; nunca usa el inmediato OpenSees.",
        "comparison": "Compara por separado inmediato, consolidación y total con la misma B, carga neta, desplante, planta 2D, perfil, nivel freático, propiedades hidráulicas y condiciones de borde. Las leyes constitutivas siguen siendo independientes. Diferencia absoluta=|OpenSees-clásico|; relativa=100*|OpenSees-clásico|/|clásico| por componente. No es error frente a mediciones de campo.",
    }


def refresh_classical_reference(records: list[dict]) -> None:
    """Recompute only the independent reference, keeping native results intact."""
    for case in records:
        model = case["model_input"]
        native_materials = case.get("opensees", {}).get("bounding_cam_clay_parameters", [])
        aligned = matched_classical_settlements(
            width_m=case["footing"]["B_m"], embedment_m=model["embedment_m"],
            q_net_kpa=model["q_net_kpa"], strata=model["strata"],
            groundwater_depth_m=model["groundwater_depth_m"],
            gamma_water_kn_m3=model["gamma_water_kn_m3"],
            exploration_depth_m=model["exploration_depth_m"],
            bcc_parameters=native_materials, drainage=model["drainage"],
            evaluation_times_years=EVALUATION_TIMES_YEARS,
            history_times_years=np.geomspace(1.0e-8, TIME_YEARS, 180).tolist(),
        )
        classic_by_time = [
            point for point in aligned["consolidation_by_time"]
            if point["time_years"] in EVALUATION_TIMES_YEARS
        ]
        case["classic_consolidation"] = clean(classic_by_time[0])
        case["classic_consolidation_by_time"] = clean(classic_by_time)
        case["classic_consolidation_history"] = clean(aligned["consolidation_history"])
        case["classic_immediate"] = clean(aligned["immediate"])
        case["classic_comparison_method"] = aligned["method"]
        case["classic_equivalent_cv_m2_year"] = clean(aligned["equivalent_cv_m2_year"])
        classic_si = aligned["immediate"]["settlement_mm"]
        case["classic_settlements_by_time"] = [{
            "time_years": point["time_years"], "Si_mm": classic_si,
            "Sc_mm": point["settlement_at_time_mm"],
            "St_mm": classic_si + point["settlement_at_time_mm"],
        } for point in classic_by_time]
        case["classic_settlement_history"] = [{
            "time_years": point["time_years"], "Si_classic_mm": classic_si,
            "Sc_classic_mm": point["Sc_classic_mm"],
            "St_classic_mm": classic_si + point["Sc_classic_mm"],
        } for point in case["classic_consolidation_history"]]
        op = case["opensees"]
        case["comparison_settlements_by_time"] = []
        if op.get("status") != "convergido":
            continue
        classic_values = {point["time_years"]: point["settlement_at_time_mm"] for point in classic_by_time}
        for point in op["snapshots"]:
            point["comparison_classic_consolidation"] = consolidation_comparison(
                point["Sc_mm"], classic_values[point["time_years"]], point["time_years"],
            )
        first = op["snapshots"][0]["comparison_classic_consolidation"]
        op["comparison_classic_consolidation"] = {**first, "classic_Sc_1y_mm": first["classic_Sc_mm"]}
        for classic in case["classic_settlements_by_time"]:
            point = next(p for p in op["snapshots"] if p["time_years"] == classic["time_years"])
            case["comparison_settlements_by_time"].append({
                "time_years": classic["time_years"],
                **{component: settlement_comparison(point[key], classic[key]) for component, key in (
                    ("immediate", "Si_mm"), ("consolidation", "Sc_mm"), ("total", "St_mm"),
                )},
            })


def build_case(column: dict) -> dict:
    size = size_square_footing_terzaghi(
        load_service_kn=float(column["Pserv_kN"]),
        embedment_m=DF_M,
        groundwater_depth_m=NF_M,
        gamma_water_kn_m3=float(CRITERIA["water_unit_weight_kn_m3"]),
        strata=STRATA,
        factor_safety=float(CRITERIA["factor_safety_bearing"]),
        footing_thickness_m=float(CRITERIA["footing_thickness_m"]),
        gamma_concrete_kn_m3=float(CRITERIA["concrete_unit_weight_kn_m3"]),
        rounding_increment_m=float(CRITERIA["rounding_increment_m"]),
        minimum_width_m=float(CRITERIA["minimum_footing_width_m"]),
    )
    b = float(size["width_m"])
    pressure = footing_pressure(
        load_service_kn=float(column["Pserv_kN"]),
        width_m=b,
        length_m=b,
        embedment_m=DF_M,
        footing_thickness_m=float(CRITERIA["footing_thickness_m"]),
        gamma_concrete_kn_m3=float(CRITERIA["concrete_unit_weight_kn_m3"]),
        strata=STRATA,
        groundwater_depth_m=NF_M,
    )
    classic_by_time = [{"time_years": years, **consolidation_settlement(
        width_m=b,
        length_m=b,
        embedment_m=DF_M,
        q_net_kpa=float(pressure["q_net_kpa"]),
        time_years=years,
        drainage=DRAINAGE,
        strata=STRATA,
        groundwater_depth_m=NF_M,
        gamma_water_kn_m3=float(CRITERIA["water_unit_weight_kn_m3"]),
        include_deeper_layers=INCLUDE_DEEPER_CLASSIC,
    )} for years in EVALUATION_TIMES_YEARS]
    model = {
        "width_m": b,
        "q_net_kpa": float(pressure["q_net_kpa"]),
        "embedment_m": DF_M,
        "strata": STRATA,
        "groundwater_depth_m": NF_M,
        "gamma_water_kn_m3": float(CRITERIA["water_unit_weight_kn_m3"]),
        "time_years": TIME_YEARS,
        "output_times_years": EVALUATION_TIMES_YEARS,
        "drainage": DRAINAGE,
        "exploration_depth_m": float(PROJECT["exploration_depth_m"]),
        "max_element_height_m": MAX_ELEMENT_HEIGHT_M,
        "time_steps": CASE_TIME_STEPS.get(column["id"], TIME_STEPS),
        "domain_width_factor": DOMAIN_WIDTH_FACTOR,
    }
    return {
        "column": clean(column),
        "footing": {
            "B_m": b,
            "L_m": b,
            "dimension_source": "Terzaghi clásico independiente; zapata cuadrada; Pserv P09; FS=3; ancho mínimo constructivo asumido=1.20 m",
            "bearing": clean(size),
            "q_contact_kPa": float(pressure["q_contact_kpa"]),
            "q_neta_kPa": float(pressure["q_net_kpa"]),
        },
        "classic_consolidation": clean(classic_by_time[0]),
        "classic_consolidation_by_time": clean(classic_by_time),
        "opensees": {"status": "pendiente"},
        "model_input": clean(model),
    }


def solve_case(case: dict) -> dict:
    result = dict(case)
    try:
        opensees = run_opensees_isolated("settlement", case["model_input"])
        snapshots = []
        for classic in case["classic_consolidation_by_time"]:
            years = float(classic["time_years"])
            matches = [point for point in opensees["history"] if math.isclose(
                float(point["time_years"]), years, rel_tol=1e-12, abs_tol=1e-12
            )]
            if len(matches) != 1:
                raise ValueError(f"OpenSees no guardó una salida exacta para {years:g} años.")
            point = matches[0]
            classic_sc = float(classic["settlement_at_time_mm"])
            op_sc = float(point["Sc_UP_mm"])
            snapshots.append({
                "time_years": years,
                "Si_mm": float(point["Si_UP_mm"]),
                "Sc_mm": op_sc,
                "St_mm": float(point["St_UP_mm"]),
                "max_excess_pore_pressure_kPa": float(point["max_abs_pore_pressure_kpa"]),
                "comparison_classic_consolidation": consolidation_comparison(op_sc, classic_sc, years),
            })
        first_year = snapshots[0]
        opensees_record = {
            "status": "convergido",
            "Si_mm": float(opensees["Si_UP_mm"]),
            # Legacy one-year keys remain explicitly one-year values.
            "Sc_1y_mm": first_year["Sc_mm"],
            "St_1y_mm": first_year["St_mm"],
            "snapshots": snapshots,
            "max_excess_pore_pressure_kPa": float(opensees["max_abs_pore_pressure_kpa"]),
            "nodes": int(opensees["nodes"]),
            "elements": int(opensees["elements"]),
            "domain_width_m": float(opensees["domain_width_m"]),
            "domain_depth_m": float(opensees["domain_depth_m"]),
            "material_model": opensees["material_model"],
            "mesh_validation": clean(opensees["mesh_validation"]),
            "constraint_handler": opensees["constraint_handler"],
            "linear_solver": opensees["linear_solver"],
            "bounding_cam_clay_parameters": clean(opensees["bounding_cam_clay_parameters"]),
            "history": compact_history(opensees["history"]),
            "comparison_classic_consolidation": {
                **first_year["comparison_classic_consolidation"],
                "classic_Sc_1y_mm": first_year["comparison_classic_consolidation"]["classic_Sc_mm"],
            },
        }
        result["opensees"] = clean(opensees_record)
    except Exception as exc:
        result["opensees"] = {
            "status": "no_convergido",
            "error": str(exc).split(" Etapas completadas:")[0],
            "failed_stage": str(getattr(exc, "stage", "desconocida")),
            "completed_stages": compact_completed_stages(getattr(exc, "completed_stages", [])),
            "stderr": str(getattr(exc, "opensees_stderr", "")),
        }
    return result


def write_payload(records: list[dict], status: str) -> None:
    try:
        import openseespy.opensees as ops
        software = {"openseespy_version": str(ops.version())}
    except Exception:
        software = {"openseespy_version": "no disponible"}
    payload = {
        "schema_version": 3,
        "project": clean(PROJECT),
        "criteria": clean(CRITERIA),
        "strata": clean(STRATA),
        "synthetic_cid_tests": clean(SYNTHETIC_BCC_TESTS),
        "software": software,
        "methodology": {
            "purpose": "Resultados fijos para el dashboard académico del taller P09.",
            "service_load_source": "Pserv de la tabla P09",
            "footing_dimensions": "Predimensionamiento cuadrado independiente con Terzaghi, Df=1.30 m y FS=3.0, con ancho mínimo constructivo asumido de 1.20 m; P09 no especifica B y L.",
            "opensees": "Análisis 2D de deformación plana transitorio u-p con 9_4_QuadUP; BoundingCamClay para CL/CH con OCR; ElasticIsotropic para ML/SP.",
            "classical_time_solution": "Difusión 1D estratificada por volúmenes finitos, con k y almacenamiento linealizado de los materiales OpenSees; presión excedente nula al nivel freático y el mismo estado de drenaje de la base.",
            "settlement_components": "El asentamiento inmediato y la consolidación a 1, 5, 10 y 20 años proceden de una misma historia OpenSees u-p; el total suma ambos componentes de esa historia.",
            "reporting_times": "Salidas exactas de OpenSees en 1, 5, 10 y 20 años; conserva la discretización del primer año y la prolonga hasta 20. Año de 365.25 días; tiempo contado desde el final de la rampa de servicio, con carga constante.",
            "synthetic_assumptions": "CID y parámetros BCC faltantes son sintéticos; no representan ensayos de laboratorio.",
            **comparison_methodology(),
        },
        "analysis": {
            "embedment_m": DF_M,
            "groundwater_depth_m": NF_M,
            "time_years": TIME_YEARS,
            "evaluation_times_years": EVALUATION_TIMES_YEARS,
            "drainage": DRAINAGE,
            "time_steps": TIME_STEPS,
            "time_steps_by_case": CASE_TIME_STEPS,
            "max_element_height_m": MAX_ELEMENT_HEIGHT_M,
            "domain_width_factor": DOMAIN_WIDTH_FACTOR,
            "model_revision": MODEL_REVISION,
            "python_executable": sys.executable,
            "workers": MAX_WORKERS,
            "history_points_saved_per_footing": "101 puntos representativos más salidas exactas en 1, 5, 10 y 20 años",
            "status": status,
            "generated_utc": datetime.now(timezone.utc).isoformat(),
        },
        "cases": records,
    }
    tmp = OUTPUT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    tmp.replace(OUTPUT)


def main() -> int:
    global OUTPUT, MAX_WORKERS
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--case", help="Ejecutar únicamente una zapata, por ejemplo C4.")
    parser.add_argument("--workers", type=int, default=MAX_WORKERS)
    parser.add_argument("--resume", action="store_true", help="Reutilizar corridas convergidas con las mismas entradas.")
    parser.add_argument("--refresh-references", action="store_true", help="Actualizar únicamente las referencias clásicas y comparaciones del JSON existente.")
    options = parser.parse_args()
    OUTPUT = options.output.resolve()
    MAX_WORKERS = max(1, options.workers)
    if options.refresh_references:
        if options.case or options.resume:
            parser.error("--refresh-references actualiza el archivo completo; no se combina con --case ni --resume.")
        if not OUTPUT.exists():
            parser.error(f"No existe el JSON de resultados: {OUTPUT}")
        saved = json.loads(OUTPUT.read_text(encoding="utf-8"))
        refresh_classical_reference(saved["cases"])
        saved["schema_version"] = 3
        saved.setdefault("methodology", {}).update(comparison_methodology())
        saved["analysis"]["references_refreshed_utc"] = datetime.now(timezone.utc).isoformat()
        tmp = OUTPUT.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(saved, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        tmp.replace(OUTPUT)
        print(f"Referencias y comparación de tres componentes actualizadas: {OUTPUT}", flush=True)
        return 0
    columns = [column for column in COLUMNS if not options.case or column["id"] == options.case]
    if not columns:
        parser.error(f"Zapata desconocida: {options.case}")
    previous = {}
    if options.resume and OUTPUT.exists():
        saved = json.loads(OUTPUT.read_text(encoding="utf-8"))
        if saved.get("analysis", {}).get("model_revision") == MODEL_REVISION:
            previous = {case["column"]["id"]: case for case in saved["cases"]}
    records = [build_case(column) for column in columns]
    for index, case in enumerate(records):
        prior = previous.get(case["column"]["id"])
        if prior and prior.get("model_input") == case["model_input"] and prior["opensees"].get("status") == "convergido":
            records[index] = prior
    write_payload(records, "en_proceso")
    by_id = {item["column"]["id"]: item for item in records}
    print(f"Preparadas {len(records)} zapatas. Iniciando {MAX_WORKERS} procesos OpenSees independientes.", flush=True)
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        pending = [item for item in records if item["opensees"].get("status") != "convergido"]
        futures = {executor.submit(solve_case, item): item["column"]["id"] for item in pending}
        finished = len(records) - len(pending)
        if finished:
            print(f"Reutilizadas {finished} corridas convergidas con idénticas entradas.", flush=True)
        for future in as_completed(futures):
            column_id = futures[future]
            solved = future.result()
            by_id[column_id] = solved
            records = [by_id[item["column"]["id"]] for item in records]
            finished += 1
            ok = solved["opensees"]["status"] == "convergido"
            print(f"[{finished}/{len(records)}] {column_id}: {'OK' if ok else 'NO CONVERGIÓ'}", flush=True)
            write_payload(records, "en_proceso" if finished < len(records) else "completo")
    refresh_classical_reference(records)
    write_payload(records, "completo")
    failures = [case["column"]["id"] for case in records if case["opensees"]["status"] != "convergido"]
    print(f"JSON: {OUTPUT}", flush=True)
    print(f"Corridas convergidas: {len(records) - len(failures)}/{len(records)}", flush=True)
    if failures:
        print("Casos sin respuesta OpenSees válida: " + ", ".join(failures), flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
