"""Columna u-p OpenSees 9_4_QuadUP para visualizar consolidacion.

Este modelo didactico de deformacion unidimensional se conserva separado de la
malla 2D de cada zapata. Usa BoundingCamClay con OCR en estratos CL/CH,
ElasticIsotropic en los demas, y no llama ni combina las formulaciones clasicas.
"""

from __future__ import annotations

from math import ceil
from typing import Any

import numpy as np

from consolidacion_opensees import (
    BCC_CLAY_CLASSES,
    propose_bounding_cam_clay_parameters,
)


def _column_depths(
    embedment_m: float,
    exploration_depth_m: float,
    strata: list[dict[str, Any]],
    max_element_height_m: float,
) -> np.ndarray:
    total_depth = exploration_depth_m - embedment_m
    breaks = {0.0, total_depth}
    for layer in strata:
        for absolute_depth in (float(layer["top_m"]), float(layer["bottom_m"])):
            local_depth = absolute_depth - embedment_m
            if 1e-8 < local_depth < total_depth - 1e-8:
                breaks.add(local_depth)

    ordered = sorted(breaks)
    values: list[float] = []
    for top, bottom in zip(ordered[:-1], ordered[1:]):
        count = max(1, int(ceil((bottom - top) / max_element_height_m)))
        segment = np.linspace(top, bottom, count + 1)
        values.extend(segment[:-1].tolist())
    values.append(total_depth)
    return np.asarray(values, dtype=float)


def _layer_at_depth(depth_m: float, strata: list[dict[str, Any]]) -> dict[str, Any]:
    for layer in strata:
        if float(layer["top_m"]) - 1e-9 <= depth_m < float(layer["bottom_m"]) - 1e-9:
            return layer
    return strata[-1]


def run_column_consolidation_opensees(
    width_m: float,
    q_net_kpa: float,
    embedment_m: float,
    strata: list[dict[str, Any]],
    time_years: float,
    drainage: str,
    groundwater_depth_m: float = 4.60,
    gamma_water_kn_m3: float = 9.81,
    exploration_depth_m: float = 21.0,
    max_element_height_m: float = 0.75,
    time_steps: int = 400,
    profile_sample_count: int = 8,
) -> dict[str, Any]:
    """Analiza una columna estratificada saturada con elementos 9_4_QuadUP.

    La sobrecarga q_net se aplica uniformemente sobre una columna de ancho B.
    Se modelan el peso propio saturado y la sobrecarga q_net. Las historias de
    presion muestran el incremento respecto del equilibrio geostatico. El
    perfil no representa la distribucion lateral bajo una zapata aislada.
    """
    try:
        import openseespy.opensees as ops
    except ImportError as exc:
        raise RuntimeError("OpenSeesPy no esta disponible en el entorno activo.") from exc

    if width_m <= 0.0 or max_element_height_m <= 0.0:
        raise ValueError("B y el tamano maximo de elemento deben ser positivos.")
    if time_years < 0.0:
        raise ValueError("El tiempo de analisis no puede ser negativo.")
    if time_steps < 1 or profile_sample_count < 2:
        raise ValueError("Se requiere al menos un paso de analisis y dos cortes de perfil.")
    if drainage not in ("Simple", "Doble"):
        raise ValueError("La condicion de drenaje debe ser Simple o Doble.")
    if gamma_water_kn_m3 <= 0.0:
        raise ValueError("El peso unitario del agua debe ser positivo en la columna u-p.")
    if embedment_m >= exploration_depth_m:
        raise ValueError("El desplante debe ser menor que la profundidad explorada.")
    if not any(float(layer["bottom_m"]) > embedment_m for layer in strata):
        raise ValueError("No hay estratos bajo la base de la zapata.")
    if any(
        float(layer.get("k_m_s") or 0.0) <= 0.0
        for layer in strata if float(layer["bottom_m"]) > embedment_m
    ):
        raise ValueError("Cada estrato de la columna requiere k > 0 m/s.")

    depths = _column_depths(
        embedment_m, exploration_depth_m, strata, max_element_height_m
    )
    element_count = len(depths) - 1
    grid_row_count = 2 * element_count + 1
    column_width = float(width_m)
    x_coordinates = (0.0, column_width / 2.0, column_width)

    def node_tag(row: int, column: int) -> int:
        return row * 3 + column + 1

    def row_depth(row: int) -> float:
        if row % 2 == 0:
            return float(depths[row // 2])
        upper = float(depths[row // 2])
        lower = float(depths[row // 2 + 1])
        return 0.5 * (upper + lower)

    pressure_nodes: set[int] = set()
    for row in range(0, grid_row_count, 2):
        for column in (0, 2):
            pressure_nodes.add(node_tag(row, column))

    element_materials: list[tuple[int, dict[str, Any], str]] = []
    material_specs: dict[tuple[str, int], tuple[dict[str, Any], dict[str, Any], int]] = {}
    for element_index in range(element_count):
        midpoint_absolute_depth = embedment_m + 0.5 * (
            float(depths[element_index]) + float(depths[element_index + 1])
        )
        layer = _layer_at_depth(midpoint_absolute_depth, strata)
        name = str(layer["name"])
        is_bcc_clay = str(layer.get("uscs", "")).upper() in BCC_CLAY_CLASSES
        material_key = (name, element_index if is_bcc_clay else -1)
        if material_key not in material_specs:
            if is_bcc_clay:
                material_spec = propose_bounding_cam_clay_parameters(
                    layer,
                    midpoint_absolute_depth,
                    strata,
                    groundwater_depth_m,
                    gamma_water_kn_m3,
                )
                # The auxiliary 1D column is intentionally saturated throughout.
                material_spec["rho"] = float(layer["gamma_sat_kn_m3"]) / 9.81
            else:
                gamma_sat = float(layer["gamma_sat_kn_m3"])
                material_spec = {
                    "model": "ElasticIsotropic",
                    "rho": gamma_sat / 9.81,
                    "E_kpa": float(layer["E_mpa"]) * 1000.0,
                    "nu": float(layer["nu"]),
                }
            material_specs[material_key] = (
                layer, material_spec, len(material_specs) + 1
            )
        material = material_specs[material_key]
        element_materials.append((material[2], layer, str(material[1]["model"])))

    ops.wipe()
    try:
        # QuadUP corner nodes have three DOFs; the four edge nodes and center
        # have only the two solid-displacement DOFs.
        ops.model("basic", "-ndm", 2, "-ndf", 3)
        for row in range(0, grid_row_count, 2):
            for column in (0, 2):
                tag = node_tag(row, column)
                ops.node(tag, x_coordinates[column], -row_depth(row))

        ops.model("basic", "-ndm", 2, "-ndf", 2)
        for row in range(grid_row_count):
            for column in range(3):
                tag = node_tag(row, column)
                if tag in pressure_nodes:
                    continue
                ops.node(tag, x_coordinates[column], -row_depth(row))

        for layer, spec, material_tag in material_specs.values():
            if spec["model"] == "BoundingCamClay":
                ops.nDMaterial(
                    "BoundingCamClay",
                    material_tag,
                    float(spec["rho"]),
                    float(spec["C"]),
                    float(spec["bulkMod_kpa"]),
                    float(spec["OCR"]),
                    float(spec["mu_o_kpa"]),
                    float(spec["alpha"]),
                    float(spec["lambda"]),
                    float(spec["h_kpa"]),
                    float(spec["m"]),
                )
            else:
                ops.nDMaterial(
                    "ElasticIsotropic", material_tag,
                    float(spec["E_kpa"]), float(spec["nu"]), float(spec["rho"]),
                )

        element_tags = []
        for element_index, (material_tag, layer, _) in enumerate(element_materials):
            top_row = 2 * element_index
            middle_row = top_row + 1
            bottom_row = top_row + 2
            tag = element_index + 1
            element_tags.append(tag)
            connectivity = (
                node_tag(bottom_row, 0), node_tag(bottom_row, 2),
                node_tag(top_row, 2), node_tag(top_row, 0),
                node_tag(bottom_row, 1), node_tag(middle_row, 2),
                node_tag(top_row, 1), node_tag(middle_row, 0),
                node_tag(middle_row, 1),
            )
            # Start highly permeable for the drained geostatic reference; the
            # measured k of each layer is restored before surcharge loading.
            ops.element(
                "9_4_QuadUP", tag, *connectivity,
                1.0, material_tag, 2.2e6, gamma_water_kn_m3 / 9.81,
                1.0, 1.0, 0.0, -9.81,
            )

        first_bcc_element_tag = next(
            (
                element_index + 1
                for element_index, (_, _, model_name) in enumerate(element_materials)
                if model_name == "BoundingCamClay"
            ),
            None,
        )
        bcc_state_parameter_tag = None
        if first_bcc_element_tag is not None:
            bcc_state_parameter_tag = 1
            ops.parameter(
                bcc_state_parameter_tag,
                "element",
                first_bcc_element_tag,
                "materialState",
            )
            ops.updateParameter(bcc_state_parameter_tag, 0.0)

        bottom_row = grid_row_count - 1
        for row in range(grid_row_count):
            is_bottom = row == bottom_row
            for column in range(3):
                tag = node_tag(row, column)
                if tag in pressure_nodes:
                    fix_pressure = row == 0 or (drainage == "Doble" and is_bottom)
                    ops.fix(tag, 1, 1 if is_bottom else 0, 1 if fix_pressure else 0)
                else:
                    ops.fix(tag, 1, 1 if is_bottom else 0)

        # The free surface moves as a rigid line, as in the OpenSees 1D
        # consolidation example; side nodes remain horizontally restrained.
        ops.equalDOF(node_tag(0, 1), node_tag(0, 0), 1, 2)
        ops.equalDOF(node_tag(0, 1), node_tag(0, 2), 1, 2)

        ops.constraints("Transformation")
        ops.numberer("RCM")
        ops.system("UmfPack")
        ops.test("NormDispIncr", 1.0e-5, 30, 0)
        ops.algorithm("Newton")
        ops.integrator("Newmark", 0.5, 0.25)
        ops.analysis("Transient")
        ops.rayleigh(0.5, 0.2, 0.0, 0.0)

        # Establish saturated self-weight as the geostatic reference state.
        status = ops.analyze(10, 500.0)
        if status != 0:
            raise RuntimeError(f"No convergio el estado geostatico 9_4_QuadUP (analyze={status}).")
        ops.loadConst("-time", 0.0)
        if bcc_state_parameter_tag is not None:
            ops.updateParameter(bcc_state_parameter_tag, 1.0)
        for element_tag, (_, layer, _) in zip(element_tags, element_materials):
            ops.parameter(10000 + element_tag, "element", element_tag, "hPerm")
            ops.parameter(20000 + element_tag, "element", element_tag, "vPerm")
            permeability = float(layer["k_m_s"]) / gamma_water_kn_m3
            ops.updateParameter(10000 + element_tag, permeability)
            ops.updateParameter(20000 + element_tag, permeability)
        base_top_displacements = np.asarray(
            [ops.nodeDisp(node_tag(0, column), 2) for column in range(3)], dtype=float
        )
        gravity_pressure_profile = np.asarray([
            0.5 * (
                float(ops.nodeVel(node_tag(2 * row, 0), 3))
                + float(ops.nodeVel(node_tag(2 * row, 2), 3))
            )
            for row in range(len(depths))
        ], dtype=float)

        # Uniform surcharge q_net over the 1 m out-of-plane strip.
        ops.setTime(0.0)
        ops.timeSeries("Linear", 2, "-factor", 1.0 / (100.0 * 0.02))
        ops.pattern("Plain", 2, 2)
        force_scale = q_net_kpa * column_width
        ops.load(node_tag(0, 0), 0.0, -force_scale / 6.0, 0.0)
        ops.load(node_tag(0, 1), 0.0, -4.0 * force_scale / 6.0)
        ops.load(node_tag(0, 2), 0.0, -force_scale / 6.0, 0.0)
        status = ops.analyze(100, 0.02)
        if status != 0:
            raise RuntimeError(f"No convergio la rampa de q_neta en la columna u-p (analyze={status}).")

        top_after_load = np.asarray(
            [ops.nodeDisp(node_tag(0, column), 2) for column in range(3)], dtype=float
        )
        immediate_mm = -float(np.mean(top_after_load - base_top_displacements)) * 1000.0
        ops.loadConst("-time", 0.0)
        ops.wipeAnalysis()
        ops.constraints("Transformation")
        ops.numberer("RCM")
        ops.system("UmfPack")
        ops.test("NormDispIncr", 1.0e-4, 80, 0)
        ops.algorithm("Newton")
        ops.integrator("Newmark", 0.5, 0.25)
        ops.analysis("Transient")

        pressure_node_tags = [
            (node_tag(2 * row, 0), node_tag(2 * row, 2))
            for row in range(len(depths))
        ]

        def capture_profiles(time_value_years: float) -> tuple[dict, dict]:
            pore_pressure = []
            excess_pressure = []
            for row, (left_tag, right_tag) in enumerate(pressure_node_tags):
                current_pressure = 0.5 * (
                    float(ops.nodeVel(left_tag, 3)) + float(ops.nodeVel(right_tag, 3))
                )
                pore_pressure.append(current_pressure)
                excess_pressure.append(current_pressure - float(gravity_pressure_profile[row]))

            stress_depths = []
            vertical_effective_stress = []
            for element_index, element_tag in enumerate(element_tags):
                response = ops.eleResponse(element_tag, "material", 9, "stress")
                if response is None or len(response) < 2:
                    raise RuntimeError(
                        "OpenSees no devolvio el esfuerzo del punto central de 9_4_QuadUP."
                    )
                stress_depths.append(
                    0.5 * (float(depths[element_index]) + float(depths[element_index + 1]))
                )
                # Material stress is effective stress; plot compression positive.
                vertical_effective_stress.append(-float(response[1]))

            return (
                {
                    "time_years": float(time_value_years),
                    "depth_m": [float(value) for value in depths],
                    "pore_pressure_kpa": pore_pressure,
                    "excess_pressure_kpa": excess_pressure,
                },
                {
                    "time_years": float(time_value_years),
                    "depth_m": stress_depths,
                    "vertical_effective_stress_kpa": vertical_effective_stress,
                },
            )

        end_seconds = float(time_years) * 365.25 * 24.0 * 3600.0
        history = [{
            "time_years": 0.0,
            "Si_UP_mm": immediate_mm,
            "Sc_UP_mm": 0.0,
            "St_UP_mm": immediate_mm,
        }]
        pressure_profiles = []
        stress_profiles = []
        initial_pressure, initial_stress = capture_profiles(0.0)
        pressure_profiles.append(initial_pressure)
        stress_profiles.append(initial_stress)

        if end_seconds > 0.0:
            sample_times = np.geomspace(1.0, end_seconds, max(time_steps, 2))
            profile_indices = set(
                np.linspace(
                    0, len(sample_times) - 1,
                    min(profile_sample_count, len(sample_times)),
                    dtype=int,
                ).tolist()
            )
            previous_time = 0.0
            for sample_index, target_time in enumerate(sample_times):
                dt = float(target_time - previous_time)
                if dt <= 0.0:
                    continue
                status = ops.analyze(1, dt)
                if status != 0:
                    raise RuntimeError(
                        f"No convergio la columna OpenSees a t={target_time / (365.25 * 24.0 * 3600.0):.5g} anos "
                        f"(analyze={status})."
                    )
                top_displacements = np.asarray(
                    [ops.nodeDisp(node_tag(0, column), 2) for column in range(3)], dtype=float
                )
                settlement_mm = -float(np.mean(top_displacements - base_top_displacements)) * 1000.0
                history.append({
                    "time_years": float(target_time / (365.25 * 24.0 * 3600.0)),
                    "Si_UP_mm": immediate_mm,
                    "Sc_UP_mm": settlement_mm - immediate_mm,
                    "St_UP_mm": settlement_mm,
                })
                if sample_index in profile_indices:
                    pressure_profile, stress_profile = capture_profiles(
                        float(target_time / (365.25 * 24.0 * 3600.0))
                    )
                    pressure_profiles.append(pressure_profile)
                    stress_profiles.append(stress_profile)
                previous_time = float(target_time)

        final = history[-1]
        final_pressure = pressure_profiles[-1]["excess_pressure_kpa"]
        return {
            "Si_UP_mm": immediate_mm,
            "Sc_UP_mm": float(final["Sc_UP_mm"]),
            "St_UP_mm": float(final["St_UP_mm"]),
            "history": history,
            "profiles": {
                "pore_pressure": pressure_profiles,
                "vertical_effective_stress": stress_profiles,
            },
            "max_abs_pore_pressure_kpa": float(max(map(abs, final_pressure), default=0.0)),
            "nodes": grid_row_count * 3,
            "elements": element_count,
            "model": " + ".join(dict.fromkeys(model for _, _, model in element_materials)) + ", 9_4_QuadUP",
        }
    finally:
        ops.wipe()
