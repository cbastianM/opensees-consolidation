"""Funciones auxiliares para el cálculo clásico de asentamientos P09.

La ruta principal de OpenSeesPy y el material BoundingCamClay están en
``consolidacion_opensees.py``. Las funciones clásicas de este módulo calculan
una referencia independiente; no se suman a los resultados de OpenSees.
"""

from __future__ import annotations

from math import ceil, log10, pi
from typing import Any

import numpy as np


def _layer_at_depth(depth_m: float, strata: list[dict[str, Any]]) -> dict[str, Any]:
    for layer in strata:
        if layer["top_m"] - 1e-9 <= depth_m < layer["bottom_m"] - 1e-9:
            return layer
    return strata[-1]


def vertical_stress_kpa(
    depth_m: float,
    strata: list[dict[str, Any]],
    groundwater_depth_m: float,
    gamma_water_kn_m3: float,
    effective: bool = False,
) -> float:
    """Integra el esfuerzo vertical total o efectivo desde el terreno natural."""
    if depth_m <= 0:
        return 0.0
    total = 0.0
    for layer in strata:
        a = max(0.0, layer["top_m"])
        b = min(depth_m, layer["bottom_m"])
        if b <= a:
            continue
        unsat_end = min(b, groundwater_depth_m)
        if unsat_end > a:
            total += (unsat_end - a) * layer["gamma_kn_m3"]
        sat_start = max(a, groundwater_depth_m)
        if b > sat_start:
            gamma = layer["gamma_sat_kn_m3"]
            if effective:
                gamma -= gamma_water_kn_m3
            total += (b - sat_start) * gamma
    return total


def soil_weight_kpa(
    top_depth_m: float,
    bottom_depth_m: float,
    strata: list[dict[str, Any]],
    groundwater_depth_m: float,
) -> float:
    """Peso total del relleno (kN/m² = kPa) entre dos cotas."""
    if bottom_depth_m <= top_depth_m:
        return 0.0
    total = 0.0
    for layer in strata:
        a = max(top_depth_m, layer["top_m"])
        b = min(bottom_depth_m, layer["bottom_m"])
        if b <= a:
            continue
        unsat_end = min(b, groundwater_depth_m)
        if unsat_end > a:
            total += (unsat_end - a) * layer["gamma_kn_m3"]
        sat_start = max(a, groundwater_depth_m)
        if b > sat_start:
            total += (b - sat_start) * layer["gamma_sat_kn_m3"]
    return total


def footing_pressure(
    load_service_kn: float,
    width_m: float,
    length_m: float,
    embedment_m: float,
    footing_thickness_m: float,
    gamma_concrete_kn_m3: float,
    strata: list[dict[str, Any]],
    groundwater_depth_m: float,
) -> dict[str, float]:
    """Calcula presión bruta de contacto y presión neta de servicio."""
    if min(width_m, length_m) <= 0:
        raise ValueError("B y L deben ser mayores que cero.")
    area = width_m * length_m
    soil_cover_top = max(0.0, embedment_m - footing_thickness_m)
    q_soil_cover = soil_weight_kpa(0.0, soil_cover_top, strata, groundwater_depth_m)
    q_concrete = gamma_concrete_kn_m3 * footing_thickness_m
    q_load = load_service_kn / area
    q_contact = q_load + q_concrete + q_soil_cover
    sigma_v0_total = vertical_stress_kpa(
        embedment_m, strata, groundwater_depth_m, 0.0, effective=False
    )
    return {
        "area_m2": area,
        "q_load_kpa": q_load,
        "q_concrete_kpa": q_concrete,
        "q_soil_cover_kpa": q_soil_cover,
        "q_contact_kpa": q_contact,
        "sigma_v0_total_kpa": sigma_v0_total,
        "q_net_kpa": q_contact - sigma_v0_total,
    }


def rectangular_stress_factor(depth_m: float, width_m: float, length_m: float) -> float:
    """Factor de esfuerzo vertical de Boussinesq bajo el centro de un rectángulo."""
    if depth_m <= 1e-9:
        return 1.0
    points, weights = np.polynomial.legendre.leggauss(12)
    xs = points * (width_m / 2.0)
    ys = points * (length_m / 2.0)
    wx = weights * (width_m / 2.0)
    wy = weights * (length_m / 2.0)
    xx, yy = np.meshgrid(xs, ys, indexing="ij")
    ww = np.outer(wx, wy)
    radius_sq = xx * xx + yy * yy + depth_m * depth_m
    kernel = 3.0 * depth_m**3 / (2.0 * pi * radius_sq**2.5)
    return float(np.clip(np.sum(ww * kernel), 0.0, 1.0))


def _average_elastic_displacement_m(
    depth_m: float, width_m: float, length_m: float,
    q_net_kpa: float, modulus_kpa: float, poisson: float,
) -> float:
    """Promedio en planta del desplazamiento de Boussinesq en un semiespacio.

    La convolución entre dos rectángulos introduce (B-|x|)(L-|y|)/A.
    Dos triángulos con transformación de Duffy evitan la singularidad en z=0.
    """
    points, weights = np.polynomial.legendre.leggauss(48)
    unit = (points + 1.0) / 2.0
    unit_weights = weights / 2.0
    s, t = np.meshgrid(unit, unit, indexing="ij")
    quadrature = np.outer(unit_weights, unit_weights)
    integral = 0.0
    for x, y in ((width_m * s, length_m * s * t),
                 (width_m * s * t, length_m * s)):
        radius = np.sqrt(x*x + y*y + depth_m*depth_m)
        kernel = 2.0 * (1.0 - poisson) / radius + depth_m**2 / radius**3
        integral += float(np.sum(
            quadrature * s * (width_m - x) * (length_m - y) * kernel
        ))
    return q_net_kpa * (1.0 + poisson) / (2.0 * pi * modulus_kpa) * 4.0 * integral


def immediate_settlement_classic(
    width_m: float, length_m: float, embedment_m: float, q_net_kpa: float,
    strata: list[dict[str, Any]], exploration_depth_m: float,
) -> dict[str, Any]:
    """Referencia elástica clásica independiente, promedio sobre B×L.

    Aproximación por estratos: cada capa usa su E y ν de P09 y aporta la
    diferencia de desplazamiento elástico entre su techo y su base. No es
    una solución multicapa exacta. La carga neta actúa en el plano excavado,
    sin factor adicional de empotramiento ni corrección de rigidez de zapata.
    """
    if min(width_m, length_m) <= 0 or embedment_m < 0 or exploration_depth_m <= embedment_m:
        raise ValueError("Geometría inválida para la referencia elástica clásica.")
    layer_results = []
    for layer in strata:
        top = max(embedment_m, float(layer["top_m"]))
        bottom = min(exploration_depth_m, float(layer["bottom_m"]))
        if bottom <= top:
            continue
        modulus = float(layer["E_mpa"]) * 1000.0
        poisson = float(layer["nu"])
        if modulus <= 0 or not -1.0 < poisson < 0.5:
            raise ValueError(f"E o ν inválido en el estrato {layer['name']}.")
        upper = _average_elastic_displacement_m(top - embedment_m, width_m, length_m, q_net_kpa, modulus, poisson)
        lower = _average_elastic_displacement_m(bottom - embedment_m, width_m, length_m, q_net_kpa, modulus, poisson)
        layer_results.append({
            "layer": layer["name"], "top_under_base_m": top - embedment_m,
            "bottom_under_base_m": bottom - embedment_m,
            "E_kPa": modulus, "nu": poisson, "settlement_mm": (upper - lower) * 1000.0,
        })
    if not layer_results:
        raise ValueError("No hay estratos activos para el asentamiento elástico clásico.")
    return {
        "settlement_mm": sum(layer["settlement_mm"] for layer in layer_results),
        "method": "Boussinesq elástico, promedio en planta y superposición aproximada por estratos",
        "reporting_location": "Promedio sobre la planta B×L",
        "depth_under_base_m": exploration_depth_m - embedment_m,
        "embedment_factor": 1.0,
        "rigidity_factor": 1.0,
        "layers": layer_results,
        "assumptions": "Carga neta uniforme en el plano de la base excavada; E y ν de P09; solo perfil explorado. No es solución multicapa exacta ni un cálculo no drenado calibrado con Eu y νu.",
        "source_url": "https://numis.northwestern.edu/thesis/Thesis-Paramita.pdf#page=38",
    }


def _strip_stress_factor(depth_m: float, x_m: float, width_m: float) -> float:
    """Boussinesq vertical stress beneath a uniform infinite strip load."""
    if depth_m <= 1e-10:
        return 1.0 if abs(x_m) < width_m / 2.0 else 0.0
    a = width_m / 2.0
    right = a - x_m
    left = -a - x_m
    angle = np.arctan(right / depth_m) - np.arctan(left / depth_m)
    rational = depth_m * (
        right / (right * right + depth_m * depth_m)
        - left / (left * left + depth_m * depth_m)
    )
    return float(np.clip((angle + rational) / pi, 0.0, 1.0))


def matched_classical_settlements(
    width_m: float,
    embedment_m: float,
    q_net_kpa: float,
    strata: list[dict[str, Any]],
    groundwater_depth_m: float,
    gamma_water_kn_m3: float,
    exploration_depth_m: float,
    bcc_parameters: list[dict[str, Any]],
    drainage: str,
    evaluation_times_years: list[float],
    history_times_years: list[float],
    max_slice_m: float = 0.25,
) -> dict[str, Any]:
    """Independent 1D classical reference aligned to the 2D OpenSees inputs.

    The footing is represented as the same plane-strain strip. Immediate
    strains use the constrained moduli supplied to OpenSees. Consolidation
    uses the same permeability, a linearized constrained storage modulus, a
    zero-excess-pressure boundary at the phreatic surface and the matching
    bottom drainage condition. Cc/Cs/OCR still govern classical compression.
    A finite-volume diffusion solve handles the layered permeability profile.
    """
    if width_m <= 0.0 or exploration_depth_m <= embedment_m:
        raise ValueError("Geometría inválida para el cálculo clásico alineado.")
    if drainage not in ("Simple", "Doble"):
        raise ValueError("La condición de drenaje debe ser Simple o Doble.")
    layer_by_name = {layer["name"]: layer for layer in strata}
    native_by_layer: dict[str, dict[str, float]] = {}
    for row in bcc_parameters:
        native_by_layer.setdefault(row["layer"], row)

    def constrained_modulus(layer: dict[str, Any]) -> float:
        native = native_by_layer.get(layer["name"])
        if native:
            bulk = float(native["bulkMod_kpa"])
            shear = float(native["mu_o_kpa"])
            modulus = bulk + 4.0 * shear / 3.0
        else:
            young = float(layer["E_mpa"]) * 1000.0
            nu = float(layer["nu"])
            modulus = young * (1.0 - nu) / ((1.0 + nu) * (1.0 - 2.0 * nu))
        if modulus <= 0.0:
            raise ValueError(f"Módulo confinado inválido en {layer['name']}.")
        return modulus

    def make_cells(top_depth: float, bottom_depth: float) -> list[dict[str, Any]]:
        cells = []
        for layer in strata:
            top = max(top_depth, float(layer["top_m"]))
            bottom = min(bottom_depth, float(layer["bottom_m"]))
            if bottom <= top:
                continue
            count = max(1, ceil((bottom - top) / max_slice_m))
            edges = np.linspace(top, bottom, count + 1)
            for upper, lower in zip(edges[:-1], edges[1:]):
                cells.append({
                    "layer": layer, "top_m": float(upper), "bottom_m": float(lower),
                    "center_m": float((upper + lower) / 2.0),
                    "thickness_m": float(lower - upper),
                    "modulus_kpa": constrained_modulus(layer),
                })
        return cells

    # Integrate the same strip-load stress field over the width used by the
    # OpenSees model when it averages settlement beneath the footing.
    x_rule, x_weights = np.polynomial.legendre.leggauss(24)
    x_points = x_rule * width_m / 2.0
    average_weights = x_weights / 2.0
    immediate_cells = make_cells(embedment_m, exploration_depth_m)
    immediate_settlement = 0.0
    immediate_layers: list[dict[str, float | str]] = []
    for layer in strata:
        contribution = 0.0
        for cell in immediate_cells:
            if cell["layer"]["name"] != layer["name"]:
                continue
            z = cell["center_m"] - embedment_m
            influence = np.asarray([_strip_stress_factor(z, x, width_m) for x in x_points])
            mean_increase = q_net_kpa * float(np.dot(average_weights, influence))
            contribution += mean_increase / cell["modulus_kpa"] * cell["thickness_m"] * 1000.0
        if any(cell["layer"]["name"] == layer["name"] for cell in immediate_cells):
            immediate_layers.append({"layer": layer["name"], "settlement_mm": contribution})
            immediate_settlement += contribution

    saturated_top = max(embedment_m, groundwater_depth_m)
    consolidation_cells = make_cells(saturated_top, exploration_depth_m)
    checkpoints = sorted(set(float(t) for t in [0.0, *evaluation_times_years, *history_times_years]))
    if not consolidation_cells:
        zero_layers = [{
            "layer": layer["name"], "thickness_m": 0.0,
            "settlement_final_mm": 0.0, "settlement_at_time_mm": 0.0,
            "cv_m2_year": None, "active": False,
        } for layer in strata]
        by_time = [{"time_years": year, "layers": zero_layers, "settlement_final_mm": 0.0, "settlement_at_time_mm": 0.0} for year in checkpoints]
        return {
            "immediate": {"settlement_mm": immediate_settlement, "method": "Boussinesq bajo franja 2D y deformación elástica con módulo confinado", "layers": immediate_layers},
            "consolidation_by_time": by_time,
            "consolidation_history": [{"time_years": year, "Sc_classic_mm": 0.0} for year in checkpoints],
            "equivalent_cv_m2_year": {}, "method": "Sin suelo saturado dentro de la profundidad explorada.",
        }

    z = np.asarray([cell["center_m"] for cell in consolidation_cells])
    dz = np.asarray([cell["thickness_m"] for cell in consolidation_cells])
    layer_names = [cell["layer"]["name"] for cell in consolidation_cells]
    mobilities = np.asarray([
        float(cell["layer"]["k_m_s"]) * (365.25 * 24.0 * 3600.0) / gamma_water_kn_m3
        for cell in consolidation_cells
    ])
    constrained = np.asarray([cell["modulus_kpa"] for cell in consolidation_cells])
    storage = 1.0 / constrained
    capacity = storage * dz
    equivalent_cv = mobilities / storage

    # Finite-volume form of mv du/dt = d[(k/gamma_w) du/dz]/dz.
    n = len(z)
    operator = np.zeros((n, n), dtype=float)
    for i in range(n - 1):
        mobility = 2.0 * mobilities[i] * mobilities[i + 1] / (mobilities[i] + mobilities[i + 1])
        conductance = mobility / (z[i + 1] - z[i])
        operator[i, i] -= conductance
        operator[i + 1, i + 1] -= conductance
        operator[i, i + 1] += conductance
        operator[i + 1, i] += conductance
    operator[0, 0] -= mobilities[0] / (dz[0] / 2.0)  # drained water-table boundary
    if drainage == "Doble":
        operator[-1, -1] -= mobilities[-1] / (dz[-1] / 2.0)
    inv_sqrt_capacity = 1.0 / np.sqrt(capacity)
    symmetric_operator = operator * inv_sqrt_capacity[:, None] * inv_sqrt_capacity[None, :]
    eigenvalues, eigenvectors = np.linalg.eigh(symmetric_operator)

    delta_sigma = np.vstack([
        q_net_kpa * np.asarray([_strip_stress_factor(depth, x, width_m) for depth in z])
        for x in x_points
    ])
    modal_initial = eigenvectors.T @ (np.sqrt(capacity)[:, None] * delta_sigma.T)
    base_stress = np.asarray([
        vertical_stress_kpa(float(depth), strata, groundwater_depth_m, gamma_water_kn_m3, effective=True)
        for depth in z
    ])
    evaluation = {}
    for year in checkpoints:
        if year <= 0.0:
            excess = delta_sigma.copy()
        else:
            decay = np.exp(eigenvalues * year)
            transformed = eigenvectors @ (decay[:, None] * modal_initial)
            excess = (inv_sqrt_capacity[:, None] * transformed).T
        effective_increment = np.maximum(delta_sigma - excess, 0.0)
        layer_results = []
        final_by_layer: dict[str, float] = {}
        time_by_layer: dict[str, float] = {}
        thickness_by_layer: dict[str, float] = {}
        for name in dict.fromkeys(layer_names):
            mask = np.asarray([item == name for item in layer_names])
            layer = layer_by_name[name]
            thickness_by_layer[name] = float(dz[mask].sum())
            final_strain = np.asarray([
                average_layer_strain(base_stress[j], delta_sigma[xi, j], layer)
                for xi in range(len(x_points)) for j in np.flatnonzero(mask)
            ]).reshape(len(x_points), int(mask.sum()))
            time_strain = np.asarray([
                average_layer_strain(base_stress[j], effective_increment[xi, j], layer)
                for xi in range(len(x_points)) for j in np.flatnonzero(mask)
            ]).reshape(len(x_points), int(mask.sum()))
            layer_index = np.flatnonzero(mask)
            if name == "E5":  # dense sand: carry water flow, negligible primary consolidation
                final_mm = time_mm = 0.0
            else:
                final_mm = float(np.dot(average_weights, final_strain @ dz[mask]) * 1000.0)
                time_mm = float(np.dot(average_weights, time_strain @ dz[mask]) * 1000.0)
            final_by_layer[name] = final_mm
            time_by_layer[name] = time_mm
            cv_values = equivalent_cv[mask]
            layer_results.append({
                "layer": name, "thickness_m": thickness_by_layer[name],
                "settlement_final_mm": final_mm, "settlement_at_time_mm": time_mm,
                "cv_m2_year": float(np.exp(np.mean(np.log(cv_values)))), "active": True,
            })
        for layer in strata:
            if layer["name"] not in final_by_layer:
                layer_results.append({
                    "layer": layer["name"], "thickness_m": 0.0,
                    "settlement_final_mm": 0.0, "settlement_at_time_mm": 0.0,
                    "cv_m2_year": None, "active": False,
                })
        layer_results.sort(key=lambda item: next(i for i, layer in enumerate(strata) if layer["name"] == item["layer"]))
        evaluation[year] = {
            "time_years": year, "layers": layer_results,
            "settlement_final_mm": sum(final_by_layer.values()),
            "settlement_at_time_mm": sum(time_by_layer.values()),
        }

    by_time = [evaluation[year] for year in checkpoints]
    saturated_moduli: dict[str, float] = {}
    for name in dict.fromkeys(layer_names):
        saturated_moduli[name] = float(np.exp(np.mean(np.log(equivalent_cv[np.asarray(layer_names) == name]))))
    return {
        "immediate": {
            "settlement_mm": immediate_settlement,
            "method": "Boussinesq para franja 2D; deformación inmediata integrada con el módulo confinado de OpenSees.",
            "reporting_location": "Promedio bajo el ancho cargado B",
            "depth_under_base_m": exploration_depth_m - embedment_m,
            "layers": immediate_layers,
        },
        "consolidation_by_time": by_time,
        "consolidation_history": [{
            "time_years": year, "Sc_classic_mm": evaluation[year]["settlement_at_time_mm"]
        } for year in checkpoints],
        "equivalent_cv_m2_year": saturated_moduli,
        "method": "Columna clásica estratificada de flujo vertical: k y módulo confinado linealizado de la corrida OpenSees; presión excedente nula en el nivel freático; base impermeable para drenaje simple y drenante para doble; compresión clásica Cc/Cs/e0/OCR.",
    }


def average_layer_strain(
    sigma0_kpa: float,
    delta_sigma_kpa: float,
    layer: dict[str, Any],
) -> float:
    """Deformación vertical de una capa por trayectoria Cs/Cc y OCR."""
    sigma0 = max(float(sigma0_kpa), 1e-6)
    sigma_final = sigma0 + delta_sigma_kpa
    if sigma_final <= 0:
        raise ValueError(
            f"El esfuerzo efectivo final sería no positivo ({sigma_final:.3f} kPa). "
            "Revise la profundidad, carga y esfuerzo inicial."
        )

    e0 = float(layer["e0"])
    if delta_sigma_kpa >= 0:
        sigma_p = max(float(layer["OCR"]) * sigma0, sigma0)
        if sigma0 >= sigma_p * (1.0 - 1e-10):
            compression = float(layer["Cc"]) * log10(sigma_final / sigma0)
        elif sigma_final <= sigma_p:
            compression = float(layer["Cs"]) * log10(sigma_final / sigma0)
        else:
            compression = (
                float(layer["Cs"]) * log10(sigma_p / sigma0)
                + float(layer["Cc"]) * log10(sigma_final / sigma_p)
            )
    else:
        compression = float(layer["Cs"]) * log10(sigma_final / sigma0)
    return compression / (1.0 + e0)


def _average_degree_consolidation(time_factor: float) -> float:
    """Promedio U(Tv) de Terzaghi 1D; Tv incorpora la longitud de drenaje.

    Tv=1 corresponde a U≈93.1%, no al 100%. La serie se evalúa también
    para tiempos mayores y alcanza el valor final de forma asintótica.
    """
    if time_factor <= 0:
        return 0.0
    terms = np.arange(0, 80, dtype=float)
    odd = 2.0 * terms + 1.0
    remainder = np.sum(
        8.0 / (pi**2 * odd**2) * np.exp(-(odd**2 * pi**2 * time_factor) / 4.0)
    )
    return float(np.clip(1.0 - remainder, 0.0, 1.0))


def consolidation_settlement(
    width_m: float,
    length_m: float,
    embedment_m: float,
    q_net_kpa: float,
    time_years: float,
    drainage: str,
    strata: list[dict[str, Any]],
    groundwater_depth_m: float,
    gamma_water_kn_m3: float,
    include_deeper_layers: bool = False,
    max_slice_m: float = 0.50,
) -> dict[str, Any]:
    """Referencia clásica independiente de consolidación primaria.

    No participa en los resultados OpenSees. E1 se reporta si queda bajo la
    base; E2-E4 son opcionales. La tasa usa cv tabulado y Terzaghi 1D.
    """
    layer_results: list[dict[str, Any]] = []
    for layer in strata:
        if layer["name"] == "E5":
            continue
        if layer["name"] != "E1" and not include_deeper_layers:
            continue
        top = max(embedment_m, float(layer["top_m"]))
        bottom = float(layer["bottom_m"])
        if bottom <= top:
            layer_results.append({
                "layer": layer["name"], "thickness_m": 0.0,
                "settlement_final_mm": 0.0, "settlement_at_time_mm": 0.0,
                "cv_m2_year": layer["cv_m2_year"], "active": False,
            })
            continue
        thickness = bottom - top
        n_slices = max(1, ceil(thickness / max_slice_m))
        dz = thickness / n_slices
        final_total_m = 0.0
        at_time_total_m = 0.0
        for i in range(n_slices):
            z_abs = top + (i + 0.5) * dz
            z_under_base = z_abs - embedment_m
            sigma0_eff = vertical_stress_kpa(
                z_abs, strata, groundwater_depth_m, gamma_water_kn_m3, effective=True
            )
            factor = rectangular_stress_factor(z_under_base, width_m, length_m)
            delta_sigma = q_net_kpa * factor
            strain = average_layer_strain(sigma0_eff, delta_sigma, layer)
            settlement_m = strain * dz
            final_total_m += settlement_m

            cv = layer.get("cv_m2_year")
            if cv and time_years > 0:
                drainage_length = thickness if drainage == "Simple" else thickness / 2.0
                tv = float(cv) * time_years / max(drainage_length**2, 1e-12)
                degree = _average_degree_consolidation(tv)
            else:
                degree = 0.0
            at_time_total_m += settlement_m * degree

        layer_results.append({
            "layer": layer["name"],
            "thickness_m": thickness,
            "settlement_final_mm": final_total_m * 1000.0,
            "settlement_at_time_mm": at_time_total_m * 1000.0,
            "cv_m2_year": layer["cv_m2_year"],
            "active": True,
        })

    return {
        "layers": layer_results,
        "settlement_final_mm": sum(x["settlement_final_mm"] for x in layer_results),
        "settlement_at_time_mm": sum(x["settlement_at_time_mm"] for x in layer_results),
    }


def consolidation_time_history(
    layer_results: list[dict[str, Any]], time_years: list[float], drainage: str,
) -> list[dict[str, float]]:
    """Precalcula la curva clásica usando la deformación final de cada capa.

    Los esfuerzos y la deformación final permanecen constantes bajo la carga
    fija; solo evoluciona U(cv*t/Hd²). No utiliza resultados OpenSees.
    """
    history = []
    for years in sorted(set(float(t) for t in time_years)):
        settlement = 0.0
        for layer in layer_results:
            thickness = float(layer["thickness_m"])
            cv = float(layer.get("cv_m2_year") or 0.0)
            if thickness <= 0.0 or cv <= 0.0:
                continue
            drainage_length = thickness if drainage == "Simple" else thickness / 2.0
            degree = _average_degree_consolidation(cv * years / drainage_length**2)
            settlement += float(layer["settlement_final_mm"]) * degree
        history.append({"time_years": years, "Sc_classic_mm": settlement})
    return history


def _coordinates_x(width_m: float, domain_width_m: float, under_footing_elements: int) -> np.ndarray:
    half_domain = domain_width_m / 2.0
    half_footing = width_m / 2.0
    outside_length = half_domain - half_footing
    n_outside = max(8, int(ceil(outside_length / 0.5)))
    left = np.linspace(-half_domain, -half_footing, n_outside + 1)[:-1]
    center = np.linspace(-half_footing, half_footing, under_footing_elements + 1)
    right = np.linspace(half_footing, half_domain, n_outside + 1)[1:]
    return np.concatenate((left, center, right))


def _depth_mesh(
    embedment_m: float,
    exploration_depth_m: float,
    strata: list[dict[str, Any]],
    max_element_height_m: float,
) -> tuple[list[float], list[tuple[float, float, dict[str, Any]]]]:
    levels = [0.0]
    vertical_layers: list[tuple[float, float, dict[str, Any]]] = []
    for layer in strata:
        top = max(embedment_m, float(layer["top_m"]))
        bottom = min(exploration_depth_m, float(layer["bottom_m"]))
        if bottom <= top:
            continue
        rel_top = top - embedment_m
        rel_bottom = bottom - embedment_m
        count = max(1, ceil((rel_bottom - rel_top) / max_element_height_m))
        segment = np.linspace(rel_top, rel_bottom, count + 1).tolist()
        levels.extend(segment[1:])
        vertical_layers.append((rel_top, rel_bottom, layer))
    return levels, vertical_layers


def run_immediate_opensees(
    width_m: float,
    q_net_kpa: float,
    embedment_m: float,
    strata: list[dict[str, Any]],
    exploration_depth_m: float = 21.0,
    under_footing_elements: int = 12,
    max_element_height_m: float = 0.50,
) -> dict[str, Any]:
    """Asentamiento inmediato con malla de elementos quad en deformación plana.

    La sección representa una zapata corrida de longitud infinita y espesor
    unitario. Se informa como aproximación 2D de la zapata real rectangular.
    """
    try:
        import openseespy.opensees as ops
    except ImportError as exc:
        raise RuntimeError(
            "OpenSeesPy no está instalado. Instale los paquetes de requirements.txt."
        ) from exc
    if width_m <= 0:
        raise ValueError("El ancho B debe ser positivo.")
    if embedment_m < 0 or embedment_m >= exploration_depth_m:
        raise ValueError("El desplante debe estar entre 0 y la profundidad explorada.")
    if not any(layer["bottom_m"] > embedment_m for layer in strata):
        raise ValueError("No hay estratos de suelo bajo el nivel de desplante.")

    domain_width = max(6.0 * width_m, 8.0)
    x_coords = _coordinates_x(width_m, domain_width, under_footing_elements)
    depth_levels, vertical_layers = _depth_mesh(
        embedment_m, exploration_depth_m, strata, max_element_height_m
    )
    y_coords = [-depth for depth in depth_levels]
    nx = len(x_coords)
    ny = len(y_coords)
    node_tag = lambda j, i: j * nx + i + 1

    ops.wipe()
    try:
        ops.model("basic", "-ndm", 2, "-ndf", 2)
        for j, y in enumerate(y_coords):
            for i, x in enumerate(x_coords):
                ops.node(node_tag(j, i), float(x), float(y))

        active_layers = {layer["name"]: layer for _, _, layer in vertical_layers}
        material_tags: dict[str, int] = {}
        for tag, (name, layer) in enumerate(active_layers.items(), start=1):
            material_tags[name] = tag
            ops.nDMaterial(
                "ElasticIsotropic", tag,
                float(layer["E_mpa"]) * 1000.0,
                float(layer["nu"]),
                0.0,
            )

        element_tag = 1
        for j in range(ny - 1):
            depth_mid = (depth_levels[j] + depth_levels[j + 1]) / 2.0
            layer = next(
                item for top, bottom, item in vertical_layers
                if top - 1e-9 <= depth_mid <= bottom + 1e-9
            )
            mat_tag = material_tags[layer["name"]]
            for i in range(nx - 1):
                # CCW: bottom-left, bottom-right, top-right, top-left.
                ops.element(
                    "quad", element_tag,
                    node_tag(j + 1, i), node_tag(j + 1, i + 1),
                    node_tag(j, i + 1), node_tag(j, i),
                    1.0, "PlaneStrain", mat_tag,
                )
                element_tag += 1

        for j in range(ny):
            for i in range(nx):
                node = node_tag(j, i)
                if j == ny - 1:
                    ops.fix(node, 1, 1)
                elif i == 0 or i == nx - 1:
                    ops.fix(node, 1, 0)

        ops.timeSeries("Linear", 1)
        ops.pattern("Plain", 1, 1)
        half_footing = width_m / 2.0
        top_nodes = [i for i, x in enumerate(x_coords) if abs(x) <= half_footing + 1e-9]
        for k in range(len(top_nodes) - 1):
            i0, i1 = top_nodes[k], top_nodes[k + 1]
            dx = float(x_coords[i1] - x_coords[i0])
            nodal_load = q_net_kpa * dx / 2.0
            ops.load(node_tag(0, i0), 0.0, -nodal_load)
            ops.load(node_tag(0, i1), 0.0, -nodal_load)

        ops.constraints("Plain")
        ops.numberer("RCM")
        ops.system("BandGeneral")
        ops.test("NormDispIncr", 1e-9, 20)
        ops.algorithm("Linear")
        ops.integrator("LoadControl", 1.0)
        ops.analysis("Static")
        status = ops.analyze(1)
        if status != 0:
            raise RuntimeError(f"OpenSeesPy no convergió; analyze devolvió {status}.")

        uy = []
        for i in top_nodes:
            disp = ops.nodeDisp(node_tag(0, i))
            uy.append(float(disp[1]))
        x_loaded = x_coords[top_nodes]
        width_loaded = float(x_loaded[-1] - x_loaded[0])
        average_uy_m = float(
            np.sum((np.asarray(uy[:-1]) + np.asarray(uy[1:]))
                   * np.diff(x_loaded) / 2.0) / width_loaded
        )
        center_uy_m = float(np.interp(0.0, x_loaded, uy))
        return {
            "settlement_average_mm": -average_uy_m * 1000.0,
            "settlement_center_mm": -center_uy_m * 1000.0,
            "nodes": nx * ny,
            "elements": element_tag - 1,
            "x_elements_under_footing": len(top_nodes) - 1,
            "domain_width_m": domain_width,
            "domain_depth_m": exploration_depth_m - embedment_m,
        }
    finally:
        ops.wipe()
