"""Predimensionamiento clásico independiente de los análisis OpenSees.

Busca el ancho mínimo de una zapata cuadrada con la ecuación de capacidad
portante de Terzaghi. Solo es una referencia preliminar por capacidad; no
calcula asentamientos ni modifica los resultados del modelo u-p.
"""

from __future__ import annotations

from math import ceil, exp, pi, tan
from typing import Any

from asentamientos import footing_pressure, vertical_stress_kpa


def _layer_at_depth(depth_m: float, strata: list[dict[str, Any]]) -> dict[str, Any]:
    for layer in strata:
        if layer["top_m"] - 1e-9 <= depth_m < layer["bottom_m"] - 1e-9:
            return layer
    return strata[-1]


def _average_effective_unit_weight(
    base_m: float,
    width_m: float,
    strata: list[dict[str, Any]],
    groundwater_depth_m: float,
    gamma_water_kn_m3: float,
) -> float:
    """Promedia γ o γ' bajo la base en un espesor B para el término Nγ."""
    bottom_m = base_m + width_m
    breaks = {base_m, bottom_m}
    if base_m < groundwater_depth_m < bottom_m:
        breaks.add(groundwater_depth_m)
    for layer in strata:
        if base_m < layer["top_m"] < bottom_m:
            breaks.add(float(layer["top_m"]))
        if base_m < layer["bottom_m"] < bottom_m:
            breaks.add(float(layer["bottom_m"]))

    ordered = sorted(breaks)
    weight = 0.0
    for top, bottom in zip(ordered[:-1], ordered[1:]):
        if bottom <= top:
            continue
        layer = _layer_at_depth((top + bottom) / 2.0, strata)
        if (top + bottom) / 2.0 >= groundwater_depth_m:
            gamma = float(layer["gamma_sat_kn_m3"]) - gamma_water_kn_m3
        else:
            gamma = float(layer["gamma_kn_m3"])
        if gamma < 0:
            raise ValueError("γsat − γw no puede ser negativo en el perfil editado.")
        weight += (bottom - top) * gamma
    return weight / width_m


def size_square_footing_terzaghi(
    *,
    load_service_kn: float,
    embedment_m: float,
    groundwater_depth_m: float,
    gamma_water_kn_m3: float,
    strata: list[dict[str, Any]],
    factor_safety: float = 3.0,
    footing_thickness_m: float = 0.55,
    gamma_concrete_kn_m3: float = 24.0,
    rounding_increment_m: float = 0.05,
    minimum_width_m: float = 1.0,
    max_width_m: float = 20.0,
) -> dict[str, Any]:
    """Retorna el primer B=L que satisface capacidad neta admisible Terzaghi."""
    if not strata:
        raise ValueError("El perfil requiere al menos un estrato.")
    if load_service_kn <= 0 or factor_safety <= 0:
        raise ValueError("La carga de servicio y el factor de seguridad deben ser positivos.")
    if (rounding_increment_m <= 0 or minimum_width_m <= 0
            or max_width_m < max(rounding_increment_m, minimum_width_m)):
        raise ValueError("Revise el incremento y el ancho máximo de búsqueda.")
    if embedment_m < 0 or groundwater_depth_m < 0:
        raise ValueError("Df y la profundidad del nivel freático no pueden ser negativos.")

    bearing_layer = _layer_at_depth(embedment_m, strata)
    phi_deg = float(bearing_layer["phi_effective_deg"])
    cohesion = float(bearing_layer["c_effective_kpa"])
    if not 0.0 <= phi_deg < 50.0 or cohesion < 0.0:
        raise ValueError("El estrato de apoyo requiere φ' entre 0° y 50° y c' no negativo.")

    phi = phi_deg * pi / 180.0
    if phi == 0.0:
        nq, nc, ngamma = 1.0, 5.7, 0.0
    else:
        nq = exp(pi * tan(phi)) * tan(pi / 4.0 + phi / 2.0) ** 2
        nc = (nq - 1.0) / tan(phi)
        # Convención clásica de Terzaghi para Nγ.
        ngamma = 1.5 * (nq - 1.0) * tan(phi)

    surcharge_effective = vertical_stress_kpa(
        embedment_m,
        strata,
        groundwater_depth_m,
        gamma_water_kn_m3,
        effective=True,
    )
    first_index = int(ceil(minimum_width_m / rounding_increment_m))
    total_count = int(ceil(max_width_m / rounding_increment_m))
    for index in range(first_index, total_count + 1):
        width_m = round(index * rounding_increment_m, 10)
        if width_m > max_width_m + 1e-9:
            break
        gamma_effective_avg = _average_effective_unit_weight(
            embedment_m,
            width_m,
            strata,
            groundwater_depth_m,
            gamma_water_kn_m3,
        )

        # Terzaghi para planta cuadrada: 1.3 cNc + q'Nq + 0.4 γ' B Nγ.
        q_net_ultimate = (
            1.3 * cohesion * nc
            + surcharge_effective * (nq - 1.0)
            + 0.4 * gamma_effective_avg * width_m * ngamma
        )
        q_net_allowable = q_net_ultimate / factor_safety
        applied = footing_pressure(
            load_service_kn=load_service_kn,
            width_m=width_m,
            length_m=width_m,
            embedment_m=embedment_m,
            footing_thickness_m=footing_thickness_m,
            gamma_concrete_kn_m3=gamma_concrete_kn_m3,
            strata=strata,
            groundwater_depth_m=groundwater_depth_m,
        )
        if applied["q_net_kpa"] <= q_net_allowable:
            return {
                "method": "Terzaghi, zapata cuadrada",
                "width_m": width_m,
                "length_m": width_m,
                "bearing_layer": bearing_layer["name"],
                "phi_effective_deg": phi_deg,
                "cohesion_effective_kpa": cohesion,
                "Nq": nq,
                "Nc": nc,
                "Ngamma": ngamma,
                "surcharge_effective_kpa": surcharge_effective,
                "gamma_effective_avg_kn_m3": gamma_effective_avg,
                "q_net_ultimate_kpa": q_net_ultimate,
                "q_net_allowable_kpa": q_net_allowable,
                "q_net_service_kpa": applied["q_net_kpa"],
                "q_contact_service_kpa": applied["q_contact_kpa"],
                "factor_safety": factor_safety,
                "load_service_kn": load_service_kn,
                "embedment_m": embedment_m,
                "groundwater_depth_m": groundwater_depth_m,
                "rounding_increment_m": rounding_increment_m,
            }

    raise ValueError(
        f"No se encontró una zapata cuadrada admisible hasta B=L={max_width_m:.2f} m. "
        "Revise las cargas, el perfil, Df y el FS."
    )
