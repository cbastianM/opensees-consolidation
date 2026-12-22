"""Consolidacion primaria acoplada u-p con OpenSeesPy.

La historia principal de asentamiento se obtiene de una malla 2D de franja
infinita y elementos 9_4_QuadUP. Las funciones clasicas viven en
``asentamientos.py`` y se invocan desde la interfaz solo como referencia
independiente; nunca se suman a esta respuesta de OpenSees.
"""

from __future__ import annotations

from math import ceil, log, sqrt
from typing import Any

import numpy as np

from asentamientos import vertical_stress_kpa
from ensayos_sinteticos import synthetic_bcc_parameters_for_layer

DEFAULT_DOMAIN_WIDTH_FACTOR = 6.0
BCC_OUTER_ELEMENT_WIDTH_M = 3.00
BCC_MIN_OUTSIDE_ELEMENTS = 3
BCC_CLAY_CLASSES = {"CL", "CH"}


class OpenSeesConvergenceError(RuntimeError):
    """Fallo de una etapa sin convertir la falta de convergencia en un resultado."""

    def __init__(self, message: str, stage: str, completed_stages: list[str],
                 constraints: str, solver: str, progress: float) -> None:
        super().__init__(message)
        self.stage = stage
        self.completed_stages = list(completed_stages)
        self.constraints = constraints
        self.solver = solver
        self.progress = progress


def validate_native_mesh(ops: Any) -> dict[str, Any]:
    """Comprueba la conectividad y la geometría que recibió OpenSees."""
    node_tags = set(ops.getNodeTags())
    connected_nodes: set[int] = set()
    neighbours: dict[int, set[int]] = {tag: set() for tag in node_tags}
    minimum_area = float("inf")
    for element_tag in ops.getEleTags():
        tags = list(ops.eleNodes(element_tag))
        if len(tags) != 9 or len(set(tags)) != 9:
            raise ValueError(f"Elemento {element_tag}: se requieren nueve nodos distintos.")
        if not set(tags).issubset(node_tags):
            raise ValueError(f"Elemento {element_tag}: contiene nodos inexistentes.")
        xy = np.asarray([ops.nodeCoord(tag) for tag in tags], dtype=float)
        if not np.isfinite(xy).all():
            raise ValueError(f"Elemento {element_tag}: coordenadas no finitas.")
        corners = xy[:4]
        area = 0.5 * float(np.sum(
            corners[:, 0] * np.roll(corners[:, 1], -1)
            - corners[:, 1] * np.roll(corners[:, 0], -1)
        ))
        if area <= 1.0e-12:
            raise ValueError(f"Elemento {element_tag}: área nula o conectividad invertida.")
        expected = np.vstack((
            (corners[0] + corners[1]) / 2,
            (corners[1] + corners[2]) / 2,
            (corners[2] + corners[3]) / 2,
            (corners[3] + corners[0]) / 2,
            np.mean(corners, axis=0),
        ))
        if not np.allclose(xy[4:], expected, rtol=0, atol=1.0e-9):
            raise ValueError(f"Elemento {element_tag}: nodos intermedios mal ubicados.")
        for index, tag in enumerate(tags):
            expected_dofs = 3 if index < 4 else 2
            if len(ops.nodeDisp(tag)) != expected_dofs:
                raise ValueError(f"Nodo {tag}: número de grados de libertad incorrecto.")
            neighbours[tag].update(tags)
        connected_nodes.update(tags)
        minimum_area = min(minimum_area, area)
    if not connected_nodes or connected_nodes != node_tags:
        raise ValueError("La malla tiene nodos aislados o no contiene elementos.")
    visited: set[int] = set()
    pending = [next(iter(node_tags))]
    while pending:
        tag = pending.pop()
        if tag not in visited:
            visited.add(tag)
            pending.extend(neighbours[tag] - visited)
    if visited != node_tags:
        raise ValueError("La malla contiene componentes desconectados.")
    return {"nodes": len(node_tags), "elements": len(ops.getEleTags()),
            "isolated_nodes": 0, "connected_components": 1,
            "minimum_element_area_m2": minimum_area}


def _x_coordinates(width_m: float, domain_width_m: float, elements_under: int) -> np.ndarray:
    half_domain = domain_width_m / 2.0
    half_footing = width_m / 2.0
    outside = half_domain - half_footing
    n_outside = max(BCC_MIN_OUTSIDE_ELEMENTS, int(ceil(outside / BCC_OUTER_ELEMENT_WIDTH_M)))
    left = np.linspace(-half_domain, -half_footing, n_outside + 1)
    under = np.linspace(-half_footing, half_footing, elements_under + 1)
    right = np.linspace(half_footing, half_domain, n_outside + 1)
    return np.unique(np.concatenate((left, under, right)))


def _depth_coordinates(
    embedment_m: float,
    exploration_depth_m: float,
    groundwater_depth_m: float,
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
    water_depth = groundwater_depth_m - embedment_m
    if 1e-8 < water_depth < total_depth - 1e-8:
        breaks.add(water_depth)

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


def _prepare_elastic_material(layer: dict[str, Any]) -> dict[str, float | str]:
    """Prepara ElasticIsotropic para estratos no clasificados como arcilla."""
    return {
        "model": "ElasticIsotropic",
        "rho": float(layer["rho_for_material"]),
        "E_kpa": float(layer["E_mpa"]) * 1000.0,
        "nu": float(layer["nu"]),
    }


def propose_bounding_cam_clay_parameters(
    layer: dict[str, Any],
    reference_depth_m: float,
    strata: list[dict[str, Any]],
    groundwater_depth_m: float,
    gamma_water_kn_m3: float,
) -> dict[str, float | str]:
    """Propone parámetros BCC y los deriva de datos P09 cuando es posible.

    Cc, Cs, E, nu, OCR y pesos unitarios se toman del perfil activo, cuyos
    valores iniciales transcriben P09. La forma de superficie C y los
    parámetros de endurecimiento se declaran como hipótesis porque P09 no
    entrega una calibración triaxial para BCC.
    """
    ocr = float(layer["OCR"])
    cc = float(layer["Cc"])
    cs = float(layer["Cs"])
    nu = float(layer["nu"])
    if ocr < 1.0:
        raise ValueError(f"{layer['name']}: BoundingCamClay requiere OCR ≥ 1.")
    if cs <= 0.0 or cc <= cs:
        raise ValueError(f"{layer['name']}: se requiere Cc > Cs > 0 para BoundingCamClay.")
    if not 0.0 <= nu < 0.5:
        raise ValueError(f"{layer['name']}: ν debe estar entre 0 y 0.5.")

    synthetic = synthetic_bcc_parameters_for_layer(layer, strata)

    # λ = Cc/ln(10); κ = Cs/ln(10), al pasar de log10 a ln.
    lambda_cc = cc / log(10.0)
    kappa_cs = cs / log(10.0)
    # C se estima con la mediana de q/p/sqrt(3/2) de los CID sintéticos a
    # 50 kPa. c' solo se convierte en fricción equivalente local; no se
    # pasa como cohesión al material. K0 se estima por deformación plana.
    k0_reference = nu / (1.0 - nu)
    sigma_v0_eff = vertical_stress_kpa(
        reference_depth_m,
        strata,
        groundwater_depth_m,
        gamma_water_kn_m3,
        effective=True,
    )
    p0_reference = sigma_v0_eff * (1.0 + 2.0 * k0_reference) / 3.0
    if p0_reference <= 0.0:
        raise ValueError(f"{layer['name']}: el esfuerzo medio efectivo de referencia debe ser positivo.")

    gamma_material = float(
        layer["gamma_sat_kn_m3"]
        if reference_depth_m >= groundwater_depth_m
        else layer["gamma_kn_m3"]
    )
    young_kpa = float(layer["E_mpa"]) * 1000.0
    mu0_derived = young_kpa / (2.0 * (1.0 + nu))
    bulk_from_e_nu = young_kpa / (3.0 * (1.0 - 2.0 * nu))
    bulk_from_cs = p0_reference / kappa_cs
    return {
        "model": "BoundingCamClay",
        "rho": gamma_material / 9.81,
        "C": float(synthetic["C"]),
        # La estimación desde E y nu mantiene el equilibrio geostático estable;
        # la estimación desde Cs queda expuesta como contraste del dato P09.
        "bulkMod_kpa": max(bulk_from_cs, bulk_from_e_nu),
        "OCR": ocr,
        "mu_o_kpa": mu0_derived,
        "alpha": float(synthetic["alpha"]),
        "lambda": lambda_cc,
        "h_kpa": float(synthetic["h_kpa"]),
        "m": float(synthetic["m"]),
        "phi_fit_synthetic_deg": float(synthetic["phi_fit_deg"]),
        "cohesion_fit_synthetic_kpa": float(synthetic["cohesion_fit_kpa"]),
        "h_secant_median_kpa": float(synthetic["h_secant_median_kpa"]),
        "kappa_derived": kappa_cs,
        "bulk_from_Cs_kpa": bulk_from_cs,
        "bulk_from_E_nu_kpa": bulk_from_e_nu,
        "K0_reference": k0_reference,
        "sigma_v0_eff_kpa": sigma_v0_eff,
        "p0_reference_kpa": p0_reference,
        "reference_depth_m": float(reference_depth_m),
    }


def build_mesh_coordinates(
    width_m: float,
    embedment_m: float,
    exploration_depth_m: float,
    groundwater_depth_m: float,
    strata: list[dict[str, Any]],
    max_element_height_m: float,
    elements_under_footing: int = 3,
    domain_width_factor: float = DEFAULT_DOMAIN_WIDTH_FACTOR,
) -> tuple[np.ndarray, np.ndarray, float]:
    """Devuelve la misma malla horizontal y vertical que usa el solver."""
    domain_width_m = max(domain_width_factor * width_m, 8.0)
    x_coordinates = _x_coordinates(width_m, domain_width_m, elements_under_footing)
    depth_coordinates = _depth_coordinates(
        embedment_m,
        exploration_depth_m,
        groundwater_depth_m,
        strata,
        max_element_height_m,
    )
    return x_coordinates, depth_coordinates, domain_width_m


def build_9_4_quadup_connectivity(
    x_coordinates: np.ndarray | list[float],
    depths: np.ndarray | list[float],
) -> tuple[list[tuple[int, float, float, str]], dict[tuple[int, int], tuple[int, ...]]]:
    """Construye la conectividad 9_4_QuadUP y sus nodos mecánicos compartidos.

    Los tags de los nodos de esquina conservan el orden de la malla original;
    los nodos de borde y centro tienen solo dos GDL mecánicos. El elemento
    interpola la presión en sus cuatro esquinas.
    """
    nx, ny = len(x_coordinates), len(depths)
    next_tag = nx * ny + 1
    auxiliary_nodes: list[tuple[int, float, float, str]] = []
    auxiliary_tags: dict[tuple[float, float], int] = {}
    connectivity: dict[tuple[int, int], tuple[int, ...]] = {}

    def corner_tag(j: int, i: int) -> int:
        return j * nx + i + 1

    def auxiliary_tag(x: float, depth: float, role: str) -> int:
        nonlocal next_tag
        key = (round(float(x), 12), round(float(depth), 12))
        if key not in auxiliary_tags:
            auxiliary_tags[key] = next_tag
            auxiliary_nodes.append((next_tag, float(x), -float(depth), role))
            next_tag += 1
        return auxiliary_tags[key]

    for j in range(ny - 1):
        for i in range(nx - 1):
            x_left, x_right = float(x_coordinates[i]), float(x_coordinates[i + 1])
            d_top, d_bottom = float(depths[j]), float(depths[j + 1])
            x_mid, d_mid = 0.5 * (x_left + x_right), 0.5 * (d_top + d_bottom)
            connectivity[(j, i)] = (
                corner_tag(j + 1, i),
                corner_tag(j + 1, i + 1),
                corner_tag(j, i + 1),
                corner_tag(j, i),
                auxiliary_tag(x_mid, d_bottom, "Borde"),
                auxiliary_tag(x_right, d_mid, "Borde"),
                auxiliary_tag(x_mid, d_top, "Borde"),
                auxiliary_tag(x_left, d_mid, "Borde"),
                auxiliary_tag(x_mid, d_mid, "Centro"),
            )
    return auxiliary_nodes, connectivity


def run_consolidation_opensees(
    width_m: float,
    q_net_kpa: float,
    embedment_m: float,
    strata: list[dict[str, Any]],
    groundwater_depth_m: float,
    gamma_water_kn_m3: float,
    time_years: float,
    drainage: str,
    exploration_depth_m: float = 21.0,
    max_element_height_m: float = 2.0,
    elements_under_footing: int = 3,
    time_steps: int = 100,
    load_time_steps: int | None = None,
    load_ramp_seconds: float = 20.0,
    domain_width_factor: float = DEFAULT_DOMAIN_WIDTH_FACTOR,
    output_times_years: list[float] | None = None,
) -> dict[str, Any]:
    """Resuelve historia de asentamiento en un modelo transitorio u-p.

    Las capas USCS CL/CH usan ``BoundingCamClay`` con OCR dentro del material;
    los otros estratos usan ``ElasticIsotropic``. ``9_4_QuadUP`` acopla los
    desplazamientos del esqueleto con presión de poros en los nodos de esquina.
    """
    try:
        import openseespy.opensees as ops
    except ImportError as exc:
        raise RuntimeError("OpenSeesPy no esta disponible en el entorno activo.") from exc

    if width_m <= 0.0 or max_element_height_m <= 0.0:
        raise ValueError("B y el tamano maximo de elemento deben ser positivos.")
    if time_years < 0.0:
        raise ValueError("El tiempo de analisis no puede ser negativo.")
    checkpoints = sorted(set(float(t) for t in (output_times_years or [])))
    if any(not np.isfinite(t) or t <= 0.0 or t > time_years for t in checkpoints):
        raise ValueError("Los tiempos de salida deben ser positivos y no superar el tiempo de análisis.")
    if time_steps < 1 or load_ramp_seconds <= 0.0:
        raise ValueError("El numero de pasos debe ser positivo y la rampa de carga debe durar mas de cero.")
    if gamma_water_kn_m3 <= 0.0:
        raise ValueError("El peso unitario del agua debe ser positivo en el modelo u-p.")
    if drainage not in ("Simple", "Doble"):
        raise ValueError("La condicion de drenaje debe ser Simple o Doble.")
    if embedment_m >= exploration_depth_m:
        raise ValueError("El desplante debe ser menor que la profundidad explorada.")
    if not any(float(layer["bottom_m"]) > embedment_m for layer in strata):
        raise ValueError("No hay estratos bajo la base de la zapata.")
    if any(float(layer.get("k_m_s") or 0.0) <= 0.0 for layer in strata if layer["bottom_m"] > embedment_m):
        raise ValueError("Cada estrato bajo la zapata requiere k > 0 m/s para el analisis u-p.")

    parameter_sequence = 1

    def allocate_parameter_tag() -> int:
        nonlocal parameter_sequence
        tag = parameter_sequence
        parameter_sequence += 1
        return tag

    x_coords, depths, domain_width = build_mesh_coordinates(
        width_m,
        embedment_m,
        exploration_depth_m,
        groundwater_depth_m,
        strata,
        max_element_height_m,
        elements_under_footing,
        domain_width_factor,
    )
    nx = len(x_coords)
    ny = len(depths)
    auxiliary_nodes, quad_connectivity = build_9_4_quadup_connectivity(x_coords, depths)

    def node_tag(j: int, i: int) -> int:
        return j * nx + i + 1

    # Las capas CL/CH usan BCC por banda de profundidad para actualizar
    # bulkMod con el esfuerzo efectivo de referencia local. Los otros suelos
    # mantienen ElasticIsotropic por estrato y condicion de saturacion.
    material_specs: dict[tuple[str, bool, int], tuple[dict[str, Any], dict[str, Any]]] = {}
    element_layers: list[tuple[int, int, int, tuple[str, bool, int]]] = []
    for j in range(ny - 1):
        local_mid = 0.5 * (depths[j] + depths[j + 1])
        absolute_mid = embedment_m + local_mid
        layer = _layer_at_depth(absolute_mid, strata)
        saturated = absolute_mid >= groundwater_depth_m - 1e-8
        is_bcc_clay = str(layer.get("uscs", "")).upper() in BCC_CLAY_CLASSES
        key = (str(layer["name"]), saturated, j if is_bcc_clay else -1)
        if key not in material_specs:
            if is_bcc_clay:
                spec = propose_bounding_cam_clay_parameters(
                    layer,
                    absolute_mid,
                    strata,
                    groundwater_depth_m,
                    gamma_water_kn_m3,
                )
            else:
                layer_for_material = dict(layer)
                gamma_material = float(
                    layer_for_material["gamma_sat_kn_m3"]
                    if saturated else layer_for_material["gamma_kn_m3"]
                )
                layer_for_material["rho_for_material"] = gamma_material / 9.81
                spec = _prepare_elastic_material(layer_for_material)
            material_specs[key] = (layer, spec)
        for i in range(nx - 1):
            element_layers.append((j, i, j * (nx - 1) + i + 1, key))

    # Inicia tensiones a nivel de desplante mediante la sobrecarga uniforme
    # existente antes de aplicar la carga neta de la zapata.
    sigma_v0_total = vertical_stress_kpa(
        embedment_m, strata, groundwater_depth_m, gamma_water_kn_m3, effective=False
    )
    loaded_nodes = [i for i, x in enumerate(x_coords) if abs(x) <= width_m / 2.0 + 1e-9]
    if len(loaded_nodes) < 2:
        raise ValueError("La malla no contiene nodos suficientes bajo la zapata.")
    loaded_x = x_coords[loaded_nodes]

    loaded_element_indices = [
        i for i in range(nx - 1)
        if x_coords[i] >= -width_m / 2.0 - 1e-9
        and x_coords[i + 1] <= width_m / 2.0 + 1e-9
    ]
    loaded_mid_nodes = [quad_connectivity[(0, i)][6] for i in loaded_element_indices]

    def average_loaded_displacement(
        corner_values: list[float] | np.ndarray,
        midpoint_values: list[float] | np.ndarray,
    ) -> float:
        """Integra la interpolación cuadrática 9_4 sobre el ancho cargado."""
        corners = np.asarray(corner_values, dtype=float)
        midpoints = np.asarray(midpoint_values, dtype=float)
        if len(corners) != len(loaded_x) or len(midpoints) != len(loaded_element_indices):
            raise ValueError("La lectura de desplazamientos no coincide con los nodos superiores de la malla.")
        dx = np.diff(loaded_x)
        area = np.sum(dx * (corners[:-1] + 4.0 * midpoints + corners[1:]) / 6.0)
        return float(area / width_m)

    stage = "construcción de la malla, materiales y condiciones de borde"
    completed_stages: list[str] = []
    ops.wipe()
    try:
        ops.model("basic", "-ndm", 2, "-ndf", 3)
        for j, local_depth in enumerate(depths):
            for i, x in enumerate(x_coords):
                ops.node(node_tag(j, i), float(x), -float(local_depth))
        for tag, x, y, _ in auxiliary_nodes:
            ops.node(tag, x, y, "-ndf", 2)

        tags: dict[tuple[str, bool, int], int] = {}
        first_bcc_material_tag: int | None = None
        for tag, (key, (layer, spec)) in enumerate(material_specs.items(), start=1):
            tags[key] = tag
            if spec["model"] == "BoundingCamClay":
                ops.nDMaterial(
                    "BoundingCamClay",
                    tag,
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
                if first_bcc_material_tag is None:
                    first_bcc_material_tag = tag
            else:
                ops.nDMaterial(
                    "ElasticIsotropic", tag,
                    float(spec["E_kpa"]), float(spec["nu"]), float(spec["rho"]),
                )

        element_permeabilities: dict[int, float] = {}
        for j, i, ele_tag, key in element_layers:
            layer, _ = material_specs[key]
            void_ratio = float(layer.get("e0") or 0.5)
            if void_ratio <= 0.0:
                raise ValueError(f"{layer['name']}: e0 debe ser positivo para 9_4_QuadUP.")
            porosity = void_ratio / (1.0 + void_ratio)
            combined_undrained_bulk_kpa = 2.2e6 / porosity
            # OpenSees recomienda iniciar la gravedad con permeabilidad alta
            # para establecer el perfil hidrostático y restaurar k antes de
            # aplicar el incremento de servicio.
            element_permeabilities[ele_tag] = (
                float(layer["k_m_s"]) / gamma_water_kn_m3
            )
            ops.element(
                "9_4_QuadUP",
                ele_tag,
                *quad_connectivity[(j, i)],
                1.0, tags[key],
                combined_undrained_bulk_kpa, gamma_water_kn_m3 / 9.81,
                1.0, 1.0, 0.0, -9.81,
            )

        bcc_element_tags = [
            ele_tag
            for _, _, ele_tag, key in element_layers
            if material_specs[key][1]["model"] == "BoundingCamClay"
        ]
        bcc_state_parameter_tag = None
        bcc_plastic_active = False
        if bcc_element_tags:
            # materialState es global en BoundingCamClay. 9_4_QuadUP requiere
            # entrar al material de un punto de integración para registrarlo.
            # Los tags de parámetros pertenecen al dominio recién creado y
            # se mantienen consecutivos desde 1 en cada zapata.
            bcc_state_parameter_tag = allocate_parameter_tag()
            ops.parameter(
                bcc_state_parameter_tag,
                "element",
                bcc_element_tags[0],
                "material",
                1,
                "materialState",
            )
            ops.updateParameter(bcc_state_parameter_tag, 0.0)

        # Mecanica: laterales ux=0 y base uy=0. Hidraulica: p=0 por encima
        # del nivel freatico; las caras drenantes se fijan a presion hidrostatica.
        for j, local_depth in enumerate(depths):
            absolute_depth = embedment_m + float(local_depth)
            above_water = absolute_depth <= groundwater_depth_m + 1e-8
            for i in range(nx):
                is_side = i in (0, nx - 1)
                is_bottom = j == ny - 1
                if above_water:
                    fix_p = 1
                else:
                    fix_p = 0
                # Top and, for double drainage, bottom are pressure boundaries.
                boundary_p = j == 0 or (drainage == "Doble" and is_bottom)
                if boundary_p and absolute_depth > groundwater_depth_m + 1e-8:
                    fix_p = 0
                ops.fix(
                    node_tag(j, i),
                    1 if is_side else 0,
                    1 if is_bottom else 0,
                    fix_p,
                )

        # 9_4_QuadUP agrega nodos de borde y centro con solo (ux, uy).
        # Se aplican las restricciones mecánicas de contorno también a ellos;
        # no se fija ni se prescribe presión en estos cinco nodos del elemento.
        x_min, x_max = float(x_coords[0]), float(x_coords[-1])
        bottom_depth = float(depths[-1])
        for tag, x, y, _ in auxiliary_nodes:
            is_side = abs(x - x_min) <= 1e-9 or abs(x - x_max) <= 1e-9
            is_bottom = abs(-y - bottom_depth) <= 1e-9
            ops.fix(tag, 1 if is_side else 0, 1 if is_bottom else 0)

        # Sobre el nivel freatico, p=0 representa la zona no saturada dentro
        # de esta aproximacion u-p; no restringe ux ni uy. Bajo el nivel
        # freatico, p queda libre en el interior y solo se prescribe en las
        # caras drenantes elegidas para el caso simple o doble.
        ops.timeSeries("Constant", 90)
        ops.pattern("Plain", 90, 90)
        has_nonzero_pressure_sp = False
        for j, local_depth in enumerate(depths):
            absolute_depth = embedment_m + float(local_depth)
            boundary_p = j == 0 or (drainage == "Doble" and j == ny - 1)
            if boundary_p and absolute_depth > groundwater_depth_m + 1e-8:
                pressure = gamma_water_kn_m3 * (absolute_depth - groundwater_depth_m)
                for i in range(nx):
                    ops.sp(node_tag(j, i), 3, pressure)
                has_nonzero_pressure_sp = True

        mesh_validation = validate_native_mesh(ops)
        # Plain elimina directamente las restricciones homogéneas de este
        # caso, sin las transformaciones adicionales de los GDL mixtos 3/2.
        # Plain NO admite SP no homogéneas; esos casos mantienen Transformation.
        # SuperLU con pivoteo resuelve el sistema u-p indefinido de OpenSees.
        constraint_handler = "Transformation" if has_nonzero_pressure_sp else "Plain"
        linear_solver = "SparseGeneral"

        # Etapa geostatica: sobrecarga uniforme a Df + peso propio del perfil.
        gravity_steps = 40
        gravity_dt = 250.0
        ops.timeSeries("Linear", 1, "-factor", 1.0 / (gravity_steps * gravity_dt))
        ops.pattern("Plain", 1, 1)
        for i in range(nx - 1):
            dx = float(x_coords[i + 1] - x_coords[i])
            total_force = -sigma_v0_total * dx
            top_mid_node = quad_connectivity[(0, i)][6]
            ops.load(node_tag(0, i), 0.0, total_force / 6.0, 0.0)
            ops.load(top_mid_node, 0.0, 4.0 * total_force / 6.0)
            ops.load(node_tag(0, i + 1), 0.0, total_force / 6.0, 0.0)

        def configure_transient(consolidation: bool = False) -> None:
            ops.constraints(constraint_handler)
            ops.numberer("RCM")
            if linear_solver == "SparseGeneral":
                ops.system("SparseGeneral", "-piv")
            else:
                ops.system(linear_solver)
            if consolidation:
                # The coupled norm contains both displacements (m) and pore
                # pressure DOFs (kPa); a mixed-unit 5e-5 limit is unnecessarily
                # strict for this transient stage. Keep a bounded, explicit
                # tolerance and allow additional equilibrium iterations.
                ops.test("NormDispIncr", 1.0e-3, 120, 0)
            else:
                ops.test("NormDispIncr", 5.0e-5, 50, 0)
            if bcc_plastic_active:
                # Line search is kept active for the plastic BCC stages; its
                # first failed Newton step cannot safely be retried because
                # BoundingCamClay does not restore its trial state on rollback.
                ops.algorithm("NewtonLineSearch", "-type", "Bisection", "-tol", 0.8)
            else:
                ops.algorithm("Newton")
            ops.integrator("Newmark", 5.0 / 6.0, 4.0 / 9.0)
            ops.analysis("Transient")

        def advance_transient_to(target_time: float, preferred_dt: float, stage_name: str) -> None:
            """Avanza OpenSees con cutback temporal si una iteración falla."""
            stage_start_time = float(ops.getTime())
            stage_duration = max(float(target_time) - stage_start_time, 0.0)
            base_dt = float(preferred_dt)
            step_dt = base_dt
            # Before BCC plasticity is activated, the material can be retried
            # safely with deeper cutbacks. After activation we still stop at
            # the first failed step because the constitutive trial state is
            # not guaranteed to roll back.
            minimum_dt = max(
                base_dt / (2048.0 if not bcc_plastic_active else 128.0),
                1.0e-6,
            )
            consecutive_successes = 0
            attempts = 0
            while float(ops.getTime()) < target_time - max(1.0e-10, target_time * 1.0e-12):
                attempts += 1
                if attempts > 20_000:
                    raise RuntimeError(f"No convergio {stage_name}: se excedio el limite de subpasos.")
                committed_time = float(ops.getTime())
                dt = min(step_dt, target_time - committed_time)
                status = ops.analyze(1, dt)
                if status == 0:
                    consecutive_successes += 1
                    if consecutive_successes >= 4 and step_dt < base_dt:
                        step_dt = min(base_dt, step_dt * 2.0)
                        consecutive_successes = 0
                    continue

                if bcc_plastic_active:
                    # Un cutback sobre BCC plástico no permite asegurar la
                    # recuperación del estado previo. Evitar comprometer una
                    # historia alterada por el intento fallido.
                    progress = ((committed_time - stage_start_time) / stage_duration
                                if stage_duration > 0 else 1.0)
                    completed_text = "; ".join(completed_stages) or "ninguna"
                    raise OpenSeesConvergenceError(
                        f"No convergio {stage_name} (analyze={status}); avance confirmado "
                        f"de etapa: {progress:.1%}. Etapas completadas: {completed_text}. "
                        f"Configuracion: {constraint_handler}/{linear_solver}. "
                        "Se detuvo la corrida porque BoundingCamClay no garantiza restaurar "
                        "su estado tras el paso fallido; para cambiar el paso se requiere "
                        "reiniciar el modelo completo. Este fallo numerico no demuestra "
                        "capacidad portante insuficiente ni justifica aumentar B o L.",
                        stage=stage_name, completed_stages=completed_stages,
                        constraints=constraint_handler, solver=linear_solver,
                        progress=progress,
                    )

                # Mantener el reloj del último paso confirmado. La capacidad
                # de rollback del material es independiente: BoundingCamClay
                # no implementa una restauración completa en revertToLastCommit.
                if abs(float(ops.getTime()) - committed_time) > 1.0e-12:
                    ops.setTime(committed_time)
                retry_dt = dt / 2.0
                if retry_dt < minimum_dt:
                    progress = (
                        (committed_time - stage_start_time) / stage_duration
                        if stage_duration > 0.0 else 1.0
                    )
                    progress = min(max(progress, 0.0), 1.0)
                    stage_diagnostic = (
                        "La carga neta de la zapata aun no se habia aplicado; revise la malla, "
                        "las condiciones de borde y la inicializacion geostatica de BoundingCamClay."
                        if "geostat" in stage_name.lower()
                        else "La falta de convergencia no demuestra una falla de capacidad portante "
                        "ni que B o L sean insuficientes. Revise la integracion constitutiva de "
                        "BoundingCamClay y la trayectoria de esfuerzos."
                    )
                    completed_text = "; ".join(completed_stages) or "ninguna"
                    raise OpenSeesConvergenceError(
                        f"No convergio {stage_name} (analyze={status}) aun reduciendo el paso "
                        f"hasta {dt:.4g} s; avance confirmado de etapa: {progress:.1%}. "
                        f"Etapas completadas: {completed_text}. "
                        f"Configuracion: {constraint_handler}/{linear_solver}. {stage_diagnostic}",
                        stage=stage_name, completed_stages=completed_stages,
                        constraints=constraint_handler, solver=linear_solver,
                        progress=progress,
                    )
                step_dt = retry_dt
                consecutive_successes = 0
                ops.test("NormDispIncr", 5.0e-5, 80, 0)
                ops.algorithm("NewtonLineSearch", "-type", "Bisection", "-tol", 0.8)
            completed_stages.append(stage_name)

        # Equilibrio geostático transitorio: la permeabilidad inicial alta
        # permite disipar la presión de exceso hasta el perfil hidrostatico.
        configure_transient()
        ops.rayleigh(0.628, 0.0, 0.0, 0.0)
        stage = "estado geostático u-p"
        advance_transient_to(
            gravity_steps * gravity_dt,
            gravity_dt,
            "la etapa geostatica u-p",
        )

        # Congelar el peso propio y el esfuerzo inicial; luego equilibrar de
        # nuevo esa misma carga con BoundingCamClay plástico activo. Así la
        # rampa de servicio parte de un estado geostático plástico equilibrado.
        ops.loadConst("-time", 0.0)
        ops.wipeAnalysis()
        configure_transient()
        if bcc_state_parameter_tag is not None:
            stage = "reequilibrio geostático plástico u-p"
            ops.updateParameter(bcc_state_parameter_tag, 1.0)
            bcc_plastic_active = True
            ops.rayleigh(0.628, 0.0, 0.0, 0.0)
            advance_transient_to(
                gravity_steps * gravity_dt,
                gravity_dt,
                "el reequilibrio geostático plástico u-p",
            )

        base_corner_displacements = np.asarray(
            [ops.nodeDisp(node_tag(0, i), 2) for i in loaded_nodes], dtype=float
        )
        base_mid_displacements = np.asarray(
            [ops.nodeDisp(tag, 2) for tag in loaded_mid_nodes], dtype=float
        )
        ops.loadConst("-time", 0.0)
        for ele_tag, permeability in element_permeabilities.items():
            h_tag = allocate_parameter_tag()
            v_tag = allocate_parameter_tag()
            ops.parameter(h_tag, "element", ele_tag, "hPerm")
            ops.parameter(v_tag, "element", ele_tag, "vPerm")
            ops.updateParameter(h_tag, permeability)
            ops.updateParameter(v_tag, permeability)
        ops.wipeAnalysis()
        configure_transient()
        # Etapa de carga de servicio. Su respuesta es el asentamiento inmediato
        # del mismo modelo u-p que luego calcula la disipacion y el asentamiento total.
        # A finer load ramp reduces abrupt plastic transitions without
        # increasing the number of output samples requested for consolidation.
        integration_steps = max(2000, int(time_steps))
        requested_load_steps = int(load_time_steps or time_steps)
        load_steps = max(2000, requested_load_steps)
        dt_load = max(load_ramp_seconds / load_steps, 0.001)
        ops.timeSeries("Linear", 2, "-factor", 1.0 / (load_steps * dt_load))
        ops.pattern("Plain", 2, 2)
        half_b = width_m / 2.0
        for i in range(nx - 1):
            left = float(x_coords[i])
            right = float(x_coords[i + 1])
            tributary = max(0.0, min(right, half_b) - max(left, -half_b))
            if tributary <= 0.0:
                continue
            total_force = -q_net_kpa * tributary
            top_mid_node = quad_connectivity[(0, i)][6]
            ops.load(node_tag(0, i), 0.0, total_force / 6.0, 0.0)
            ops.load(top_mid_node, 0.0, 4.0 * total_force / 6.0)
            ops.load(node_tag(0, i + 1), 0.0, total_force / 6.0, 0.0)
        stage = "rampa de carga de servicio u-p"
        load_duration = load_steps * dt_load
        advance_transient_to(
            float(ops.getTime()) + load_duration,
            dt_load,
            "la rampa de carga de servicio u-p",
        )

        loaded_corner_displacements = np.asarray(
            [ops.nodeDisp(node_tag(0, i), 2) for i in loaded_nodes], dtype=float
        )
        loaded_mid_displacements = np.asarray(
            [ops.nodeDisp(tag, 2) for tag in loaded_mid_nodes], dtype=float
        )
        immediate_mm = -average_loaded_displacement(
            loaded_corner_displacements - base_corner_displacements,
            loaded_mid_displacements - base_mid_displacements,
        ) * 1000.0
        ops.loadConst("-time", 0.0)
        ops.wipeAnalysis()
        configure_transient(consolidation=True)

        end_seconds = float(time_years) * 365.25 * 24.0 * 3600.0
        pressure_nodes = [
            (node_tag(j, i), embedment_m + float(local_depth))
            for j, local_depth in enumerate(depths)
            if embedment_m + float(local_depth) > groundwater_depth_m + 1e-8
            for i in range(nx)
        ]

        def maximum_excess_pressure() -> float:
            excess = [
                abs(
                    float(ops.nodeVel(tag, 3))
                    - gamma_water_kn_m3 * max(absolute_depth - groundwater_depth_m, 0.0)
                )
                for tag, absolute_depth in pressure_nodes
            ]
            return max(excess, default=0.0)

        history = [{
            "time_years": 0.0,
            "Si_UP_mm": immediate_mm,
            "Sc_UP_mm": 0.0,
            "St_UP_mm": immediate_mm,
            "max_abs_pore_pressure_kpa": maximum_excess_pressure(),
        }]
        if end_seconds > 0.0:
            if end_seconds <= 1.0:
                sample_times = np.linspace(
                    end_seconds / integration_steps, end_seconds, integration_steps
                )
            else:
                # The small first intervals resolve the BCC transition toward
                # normal consolidation before the logarithmic long-time steps.
                # Preserve the first reporting horizon's discretization when
                # extending a saved analysis; later horizons continue that
                # logarithmic spacing instead of coarsening the first year.
                first_end = (checkpoints[0] * 365.25 * 24.0 * 3600.0
                             if checkpoints else end_seconds)
                sample_times = np.geomspace(1.0e-4, first_end, integration_steps)
                if first_end < end_seconds:
                    log_step = np.log(first_end / 1.0e-4) / (integration_steps - 1)
                    extra_steps = max(1, int(np.ceil(np.log(end_seconds / first_end) / log_step)))
                    extension = np.geomspace(first_end, end_seconds, extra_steps + 1)[1:]
                    sample_times = np.concatenate((sample_times, extension))
            if checkpoints:
                checkpoint_seconds = np.asarray(checkpoints) * 365.25 * 24.0 * 3600.0
                sample_times = np.unique(np.concatenate((sample_times, checkpoint_seconds)))
            previous_time = 0.0
            for target_time in sample_times:
                dt = float(target_time - previous_time)
                if dt <= 0.0:
                    continue
                stage = (
                    "consolidación transitoria u-p a "
                    f"t={target_time / (365.25 * 24.0 * 3600.0):.5g} años"
                )
                advance_transient_to(
                    float(ops.getTime()) + dt,
                    dt,
                    "la consolidacion u-p a "
                    f"t={target_time / (365.25 * 24.0 * 3600.0):.5g} años",
                )
                current_corner_displacements = np.asarray(
                    [ops.nodeDisp(node_tag(0, i), 2) for i in loaded_nodes], dtype=float
                )
                current_mid_displacements = np.asarray(
                    [ops.nodeDisp(tag, 2) for tag in loaded_mid_nodes], dtype=float
                )
                total_mm = -average_loaded_displacement(
                    current_corner_displacements - base_corner_displacements,
                    current_mid_displacements - base_mid_displacements,
                ) * 1000.0
                max_p = maximum_excess_pressure()
                history.append({
                    "time_years": float(target_time / (365.25 * 24.0 * 3600.0)),
                    "Si_UP_mm": immediate_mm,
                    "Sc_UP_mm": total_mm - immediate_mm,
                    "St_UP_mm": total_mm,
                    "max_abs_pore_pressure_kpa": max_p,
                })
                previous_time = float(target_time)

        final = history[-1]
        material_models = list(dict.fromkeys(
            str(spec["model"]) for _, spec in material_specs.values()
        ))
        bcc_parameters = [
            {
                "layer": str(layer["name"]),
                "saturated": bool(saturated),
                **{
                    key: value
                    for key, value in spec.items()
                    if key != "model"
                },
            }
            for (layer_name, saturated, _), (layer, spec) in material_specs.items()
            if spec["model"] == "BoundingCamClay"
        ]
        return {
            "Si_UP_mm": immediate_mm,
            "Sc_UP_mm": float(final["Sc_UP_mm"]),
            "St_UP_mm": float(final["St_UP_mm"]),
            "max_abs_pore_pressure_kpa": float(final["max_abs_pore_pressure_kpa"]),
            "history": history,
            "nodes": nx * ny + len(auxiliary_nodes),
            "elements": len(element_layers),
            "domain_width_m": domain_width,
            "domain_depth_m": exploration_depth_m - embedment_m,
            "material_model": " + ".join(material_models) + ", 9_4_QuadUP",
            "bounding_cam_clay_parameters": bcc_parameters,
            "permeability_used_m_s": True,
            "mesh_validation": mesh_validation,
            "constraint_handler": constraint_handler,
            "linear_solver": linear_solver,
        }
    except Exception as exc:
        if "See stderr output" in str(exc):
            raise RuntimeError(
                f"OpenSeesPy abortó durante {stage}. Consulte el stderr de OpenSeesPy; "
                "no se guardó ningún asentamiento de esta corrida."
            ) from exc
        raise
    finally:
        ops.wipe()
