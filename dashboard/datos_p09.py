"""Datos transcritos de P09_Guia_estudiante.docx.

Las cargas de servicio se usan en asentamientos. Las dimensiones de zapatas
no aparecen en las tablas de la guía y por eso quedan como entradas del usuario.
Unidades: m, kN, kPa, kN/m³, MPa para E en la tabla original.
"""

PROJECT = {
    "name": "Edificio de Parqueaderos Santa Rosalía",
    "location": "Sincelejo, Sucre",
    "floors": 6,
    "column_count": 24,
    "plan_x_m": 30.10,
    "plan_y_m": 27.50,
    "groundwater_depth_m": 4.60,
    "exploration_depth_m": 21.00,
    "service_pressure_kpa": 42.0,
}

CRITERIA = {
    "factor_safety_bearing": 3.0,
    "load_factor": 1.4,
    "footing_thickness_m": 0.55,
    "concrete_unit_weight_kn_m3": 24.0,
    "water_unit_weight_kn_m3": 9.81,
    "settlement_limit_mm": 25.0,
    "angular_distortion_limit": 1 / 500,
    "rounding_increment_m": 0.05,
    # Ancho mínimo constructivo adoptado para este prototipo; P09 no fija B/L.
    "minimum_footing_width_m": 1.2,
    "initial_shape_ratio_l_over_b": 1.0,
}

# E se convierte de MPa a kPa al cargar el modelo.
STRATA = [
    {
        "name": "E1", "uscs": "CL", "top_m": 0.00, "bottom_m": 1.30,
        "n_spt_min": 8, "n_spt_max": 12,
        "gamma_kn_m3": 17.4, "gamma_sat_kn_m3": 18.6,
        "phi_effective_deg": 24.0, "c_effective_kpa": 18.0,
        "phi_undrained_deg": 0.0, "cu_kpa": 64.0,
        "E_mpa": 11.0, "nu": 0.34, "Cc": 0.140, "Cs": 0.028,
        "e0": 0.72, "OCR": 2.0, "water_content_pct": 24.0,
        "cv_m2_year": 6.0, "k_m_s": 3.7e-9,
        "description": "Relleno arcilloso compactado, de compacidad errática; no se recomienda como estrato de apoyo.",
        "design_role": "Relleno superficial; retirarlo al apoyar en E2. Si queda bajo Df, su variabilidad se simplifica con los parámetros de P09.",
    },
    {
        "name": "E2", "uscs": "CH", "top_m": 1.30, "bottom_m": 6.90,
        "n_spt_min": 11, "n_spt_max": 17,
        "gamma_kn_m3": 17.0, "gamma_sat_kn_m3": 18.3,
        "phi_effective_deg": 21.0, "c_effective_kpa": 22.0,
        "phi_undrained_deg": 0.0, "cu_kpa": 88.0,
        "E_mpa": 8.0, "nu": 0.40, "Cc": 0.360, "Cs": 0.090,
        "e0": 0.94, "OCR": 3.5, "water_content_pct": 31.0,
        "cv_m2_year": 2.2, "k_m_s": 4.8e-9,
        "description": "Arcilla expansiva de alta plasticidad; escenario de apoyo de referencia.",
        "design_role": "Estrato de apoyo de referencia; revisar expansión, OCR y consolidación primaria.",
    },
    {
        "name": "E3", "uscs": "CL", "top_m": 6.90, "bottom_m": 11.80,
        "n_spt_min": 13, "n_spt_max": 21,
        "gamma_kn_m3": 18.4, "gamma_sat_kn_m3": 19.5,
        "phi_effective_deg": 24.0, "c_effective_kpa": 26.0,
        "phi_undrained_deg": 0.0, "cu_kpa": 108.0,
        "E_mpa": 18.0, "nu": 0.35, "Cc": 0.210, "Cs": 0.040,
        "e0": 0.74, "OCR": 2.6, "water_content_pct": 28.0,
        "cv_m2_year": 3.8, "k_m_s": 5.3e-9,
        "description": "Arcilla limosa firme.",
        "design_role": "Arcilla bajo E2; contribuye a deformaciones y consolidación del perfil.",
    },
    {
        "name": "E4", "uscs": "ML", "top_m": 11.80, "bottom_m": 16.40,
        "n_spt_min": 17, "n_spt_max": 25,
        "gamma_kn_m3": 18.8, "gamma_sat_kn_m3": 19.8,
        "phi_effective_deg": 29.0, "c_effective_kpa": 16.0,
        "phi_undrained_deg": 0.0, "cu_kpa": 140.0,
        "E_mpa": 28.0, "nu": 0.32, "Cc": 0.130, "Cs": 0.026,
        "e0": 0.60, "OCR": 2.0, "water_content_pct": 22.0,
        "cv_m2_year": 8.0, "k_m_s": 3.3e-7,
        "description": "Limo arenoso muy firme, sensible a cambios de humedad.",
        "design_role": "Unidad de transición limo-arena; ElasticIsotropic es una idealización lineal provisional.",
    },
    {
        "name": "E5", "uscs": "SP", "top_m": 16.40, "bottom_m": 21.00,
        "n_spt_min": 36, "n_spt_max": 53,
        "gamma_kn_m3": 19.6, "gamma_sat_kn_m3": 20.7,
        "phi_effective_deg": 36.0, "c_effective_kpa": 0.0,
        "phi_undrained_deg": None, "cu_kpa": None,
        "E_mpa": 48.0, "nu": 0.30, "Cc": 0.020, "Cs": 0.004,
        "e0": 0.48, "OCR": 1.0, "water_content_pct": 18.0,
        "cv_m2_year": None, "k_m_s": 3.8e-5,
        "description": "Arena densa; sin consolidación primaria significativa.",
        "design_role": "Estrato competente profundo; su profundidad puede volver costoso alcanzarlo con cimentación superficial.",
    },
]

# 22 columnas en la retícula y dos columnas auxiliares (L1, L2), según Tabla 3.
COLUMNS = [
    {"id": "A1", "x_m": 0.00, "y_m": 0.00, "Pult_kN": 550,  "Pserv_kN": 393,  "position": "esquina"},
    {"id": "A2", "x_m": 5.10, "y_m": 0.00, "Pult_kN": 1190, "Pserv_kN": 850,  "position": "borde"},
    {"id": "A3", "x_m": 10.70, "y_m": 0.00, "Pult_kN": 1240, "Pserv_kN": 886,  "position": "esquina"},
    {"id": "A4", "x_m": 16.10, "y_m": 0.00, "Pult_kN": 1180, "Pserv_kN": 843,  "position": "esquina"},
    {"id": "A5", "x_m": 22.00, "y_m": 0.00, "Pult_kN": 1240, "Pserv_kN": 886,  "position": "borde"},
    {"id": "A6", "x_m": 27.20, "y_m": 0.00, "Pult_kN": 625,  "Pserv_kN": 446,  "position": "esquina"},
    {"id": "B1", "x_m": 0.00, "y_m": 7.60, "Pult_kN": 1015, "Pserv_kN": 725,  "position": "borde"},
    {"id": "B2", "x_m": 5.10, "y_m": 7.60, "Pult_kN": 2115, "Pserv_kN": 1511, "position": "borde"},
    {"id": "B5", "x_m": 22.00, "y_m": 7.60, "Pult_kN": 2290, "Pserv_kN": 1636, "position": "borde"},
    {"id": "B6", "x_m": 27.20, "y_m": 7.60, "Pult_kN": 1015, "Pserv_kN": 725,  "position": "borde"},
    {"id": "C1", "x_m": 0.00, "y_m": 13.40, "Pult_kN": 955,  "Pserv_kN": 682,  "position": "borde"},
    {"id": "C2", "x_m": 5.10, "y_m": 13.40, "Pult_kN": 2190, "Pserv_kN": 1564, "position": "interior"},
    {"id": "C3", "x_m": 10.70,"y_m": 13.40, "Pult_kN": 2020, "Pserv_kN": 1443, "position": "borde"},
    {"id": "C4", "x_m": 16.10,"y_m": 13.40, "Pult_kN": 2330, "Pserv_kN": 1664, "position": "borde"},
    {"id": "C5", "x_m": 22.00,"y_m": 13.40, "Pult_kN": 2285, "Pserv_kN": 1632, "position": "interior"},
    {"id": "C6", "x_m": 27.20,"y_m": 13.40, "Pult_kN": 1015, "Pserv_kN": 725,  "position": "borde"},
    {"id": "D1", "x_m": 0.00, "y_m": 20.80, "Pult_kN": 555,  "Pserv_kN": 396,  "position": "esquina"},
    {"id": "D2", "x_m": 5.10, "y_m": 20.80, "Pult_kN": 1085, "Pserv_kN": 775,  "position": "borde"},
    {"id": "D3", "x_m": 10.70,"y_m": 20.80, "Pult_kN": 1135, "Pserv_kN": 811,  "position": "borde"},
    {"id": "D4", "x_m": 16.10,"y_m": 20.80, "Pult_kN": 1285, "Pserv_kN": 918,  "position": "borde"},
    {"id": "D5", "x_m": 22.00,"y_m": 20.80, "Pult_kN": 1250, "Pserv_kN": 893,  "position": "borde"},
    {"id": "D6", "x_m": 27.20,"y_m": 20.80, "Pult_kN": 575,  "Pserv_kN": 411,  "position": "esquina"},
    {"id": "L1", "x_m": 24.40,"y_m": -3.50, "Pult_kN": 165,  "Pserv_kN": 118,  "position": "esquina"},
    {"id": "L2", "x_m": -2.90,"y_m": 24.00, "Pult_kN": 190,  "Pserv_kN": 136,  "position": "esquina"},
]
