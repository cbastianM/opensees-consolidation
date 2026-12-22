"""Ensayos CID ficticios y semilla BCC para el prototipo P09.

Las curvas sintéticas usan c' y phi' de P09 como objetivos de resistencia.
Como BoundingCamClay no tiene un parámetro de cohesión, c' se convierte
solamente en una fricción equivalente local para estimar C en un confinamiento
de referencia; el material no recibe un término cohesivo. Las deformaciones
de pico se suponen. No son datos de laboratorio.
"""

from __future__ import annotations

from math import asin, cos, degrees, radians, sin, sqrt
from statistics import median
from typing import Any

from datos_p09 import STRATA

SYNTHETIC_BCC_PARAMETER_SEED = {
    # Supuestos sintéticos explícitos para el prototipo P09.
    "alpha": 0.0,
    "m": 0.0,
}

SYNTHETIC_CID_CONFINING_KPA = (50.0, 100.0, 200.0)
SYNTHETIC_CID_C_REFERENCE_KPA = 50.0
_PEAK_AXIAL_STRAIN_PCT = {
    "E1": (1.25, 1.50, 1.75),
    "E2": (3.09, 4.12, 5.15),
    "E3": (1.50, 1.75, 2.00),
}
_PEAK_VOLUME_STRAIN_PCT = {
    "E1": (-0.10, 0.00, 0.10),
    "E2": (-0.30, -0.10, 0.20),
    "E3": (-0.20, 0.05, 0.25),
}


def _synthetic_triaxial_q_peak_kpa(
    cohesion_kpa: float,
    phi_deg: float,
    confinement_kpa: float,
) -> float:
    """Objetivo CID ficticio basado en la resistencia efectiva transcrita."""
    phi = radians(phi_deg)
    denominator = 1.0 - sin(phi)
    return (
        2.0 * cohesion_kpa * cos(phi)
        + 2.0 * confinement_kpa * sin(phi)
    ) / denominator


def build_synthetic_cid_tests(strata: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Build clearly labeled CID targets from the current clay inputs.

    P09 c' and phi' supply synthetic target q peaks. Only the C calibration
    maps these targets to an equivalent friction ratio at a reference stress;
    no cohesion parameter is passed to BoundingCamClay. Peak strains remain
    explicit prototype assumptions.
    """
    if strata is None:
        strata = STRATA
    rows: list[dict[str, Any]] = []
    clay_layers = [layer for layer in strata if layer["uscs"] in {"CL", "CH"}]
    for layer in clay_layers:
        axial_strains = _PEAK_AXIAL_STRAIN_PCT[layer["name"]]
        volume_strains = _PEAK_VOLUME_STRAIN_PCT[layer["name"]]
        for index, confinement in enumerate(SYNTHETIC_CID_CONFINING_KPA):
            q_peak = _synthetic_triaxial_q_peak_kpa(
                float(layer["c_effective_kpa"]),
                float(layer["phi_effective_deg"]),
                confinement,
            )
            rows.append({
                "Estrato": f"{layer['name']} · {layer['uscs']}",
                "Ensayo": f"CID sintético · σ′₃={confinement:.0f} kPa",
                "σ′₃ (kPa)": confinement,
                "OCR P09": float(layer["OCR"]),
                "q pico objetivo (kPa)": round(q_peak, 1),
                "εa en pico (%)": axial_strains[index],
                "εv en pico (%)": volume_strains[index],
            })
    return rows


SYNTHETIC_BCC_TESTS = build_synthetic_cid_tests()


def synthetic_bcc_parameters_for_layer(
    layer: dict[str, Any],
    strata: list[dict[str, Any]] | None = None,
) -> dict[str, float | str]:
    """Estima los faltantes BCC desde CID sintéticos y conserva OCR de P09.

    C se estima como mediana de q/p/sqrt(3/2) en CID sintéticos a 50 kPa,
    promediada entre arcillas para reducir saltos en las interfaces. Es una
    fricción equivalente local que no introduce cohesión explícita. h usa la
    mediana de q_pico/epsilon_a_pico. m=0 adopta endurecimiento lineal.
    """
    layer_name = str(layer["name"])
    current_tests = (
        build_synthetic_cid_tests(strata)
        if strata is not None
        else SYNTHETIC_BCC_TESTS
    )
    tests = [row for row in current_tests if row["Estrato"].startswith(f"{layer_name} ·")]
    if len(tests) < 2:
        raise ValueError(f"No hay suficientes CID sintéticos para calibrar {layer_name}.")

    x = [float(row["σ′₃ (kPa)"]) for row in tests]
    y = [float(row["q pico objetivo (kPa)"]) for row in tests]
    x_mean = sum(x) / len(x)
    y_mean = sum(y) / len(y)
    denominator = sum((value - x_mean) ** 2 for value in x)
    slope = sum((xv - x_mean) * (yv - y_mean) for xv, yv in zip(x, y)) / denominator
    intercept = y_mean - slope * x_mean

    sin_phi = max(0.0, min(0.999999, slope / (slope + 2.0)))
    phi_fit_deg = degrees(asin(sin_phi))
    cohesion_fit_kpa = intercept * (1.0 - sin_phi) / (2.0 * max(cos(asin(sin_phi)), 1e-9))
    # q/p promedio por estrato se conserva como diagnóstico sintético.
    c_axis_ratios = [
        float(row["q pico objetivo (kPa)"])
        / (
            float(row["σ′₃ (kPa)"])
            + float(row["q pico objetivo (kPa)"]) / 3.0
        )
        / sqrt(1.5)
        for row in tests
    ]
    c_axis_ratio_fit = float(median(c_axis_ratios))
    reference_ratios = [
        float(row["q pico objetivo (kPa)"])
        / (
            float(row["σ′₃ (kPa)"])
            + float(row["q pico objetivo (kPa)"]) / 3.0
        )
        / sqrt(1.5)
        for row in current_tests
        if float(row["σ′₃ (kPa)"]) == SYNTHETIC_CID_C_REFERENCE_KPA
    ]
    if not reference_ratios:
        raise ValueError("Faltan CID sintéticos al confinamiento de referencia de 50 kPa.")
    # Compartir el valor suaviza la transición E2-E3 de la malla gruesa.
    c_axis_ratio = float(median(reference_ratios))

    h_secants = [
        float(row["q pico objetivo (kPa)"])
        / (float(row["εa en pico (%)"]) / 100.0)
        for row in tests
    ]
    return {
        "C": c_axis_ratio,
        "C_fit_synthetic": c_axis_ratio_fit,
        "alpha": float(SYNTHETIC_BCC_PARAMETER_SEED["alpha"]),
        "h_kpa": float(median(h_secants)),
        "m": float(SYNTHETIC_BCC_PARAMETER_SEED["m"]),
        "phi_fit_deg": phi_fit_deg,
        "cohesion_fit_kpa": cohesion_fit_kpa,
        "h_secant_median_kpa": float(median(h_secants)),
        "synthetic_test_count": float(len(tests)),
    }
