"""Dashboard de resultados fijos del taller P09."""

from __future__ import annotations

import json
from pathlib import Path

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st

from consolidacion_opensees import build_9_4_quadup_connectivity, build_mesh_coordinates

ROOT = Path(__file__).resolve().parent
RESULTS_PATH = ROOT / "resultados_p09.json"

st.set_page_config(
    page_title="Resultados de asentamientos · P09",
    page_icon=":material/foundation:",
    layout="wide",
    initial_sidebar_state="collapsed",
)


@st.cache_data(show_spinner=False, max_entries=4)
def load_results(file_path: str, modified_ns: int) -> dict:
    """Lee el conjunto calculado; mtime_ns invalida caché tras regenerarlo."""
    del modified_ns
    with Path(file_path).open("r", encoding="utf-8") as stream:
        return json.load(stream)


if not RESULTS_PATH.exists():
    st.title("Resultados de asentamientos · Taller P09")
    st.error("Aún no se ha generado resultados_p09.json. Ejecute generar_resultados_p09.py para analizar las zapatas.")
    st.stop()

payload = load_results(str(RESULTS_PATH), RESULTS_PATH.stat().st_mtime_ns)
cases = payload.get("cases", [])
analysis = payload.get("analysis", {})
successful = [case for case in cases if case.get("opensees", {}).get("status") == "convergido"]
failed = [case for case in cases if case.get("opensees", {}).get("status") != "convergido"]


def time_label(years: float) -> str:
    return f"{years:g} {'año' if years == 1 else 'años'}"


def opensees_at_time(case: dict, years: float) -> dict:
    op = case.get("opensees", {})
    for snapshot in op.get("snapshots", []):
        if np.isclose(float(snapshot["time_years"]), years, rtol=1e-12, atol=1e-12):
            return snapshot
    if years == 1 and "Sc_1y_mm" in op:
        return {
            "time_years": 1.0, "Si_mm": op.get("Si_mm"),
            "Sc_mm": op.get("Sc_1y_mm"), "St_mm": op.get("St_1y_mm"),
            "comparison_classic_consolidation": op.get("comparison_classic_consolidation", {}),
        }
    return {}


def classic_at_time(case: dict, years: float) -> dict:
    for snapshot in case.get("classic_consolidation_by_time", []):
        if np.isclose(float(snapshot["time_years"]), years, rtol=1e-12, atol=1e-12):
            return snapshot
    return case.get("classic_consolidation", {}) if years == 1 else {}


SETTLEMENT_COMPONENTS = {
    "immediate": ("Asentamiento inmediato", "Si_mm"),
    "consolidation": ("Asentamiento por consolidación", "Sc_mm"),
    "total": ("Asentamiento total", "St_mm"),
}


def classic_settlements_at_time(case: dict, years: float) -> dict:
    for point in case.get("classic_settlements_by_time", []):
        if np.isclose(float(point["time_years"]), years, rtol=1e-12, atol=1e-12):
            return point
    return {}


def comparison_at_time(case: dict, years: float) -> dict:
    for point in case.get("comparison_settlements_by_time", []):
        if np.isclose(float(point["time_years"]), years, rtol=1e-12, atol=1e-12):
            return point
    return {}


def component_comparison_rows() -> pd.DataFrame:
    rows = []
    for case in successful:
        for point in case.get("comparison_settlements_by_time", []):
            for component, (label, _) in SETTLEMENT_COMPONENTS.items():
                comparison = point[component]
                rows.append({
                    "Zapata": case["column"]["id"], "Tiempo (años)": point["time_years"],
                    "Componente": label, "OpenSees (mm)": comparison["opensees_mm"],
                    "Clásico (mm)": comparison["classic_mm"],
                    "Diferencia firmada (mm)": comparison["signed_error_mm"],
                    "Diferencia absoluta (mm)": comparison["absolute_error_mm"],
                    "Diferencia relativa (%)": comparison["relative_error_percent"],
                })
    return pd.DataFrame(rows, columns=[
        "Zapata", "Tiempo (años)", "Componente", "OpenSees (mm)", "Clásico (mm)",
        "Diferencia firmada (mm)", "Diferencia absoluta (mm)", "Diferencia relativa (%)",
    ])


def time_comparison_rows() -> pd.DataFrame:
    rows = []
    for case in successful:
        for years in available_years:
            point = opensees_at_time(case, years)
            classic = classic_at_time(case, years)
            classic_components = classic_settlements_at_time(case, years)
            comparison = comparison_at_time(case, years)
            if not point or not classic:
                continue
            row = {
                "Zapata": case["column"]["id"], "Tiempo (años)": float(years),
                "Inmediato OpenSees (mm)": point["Si_mm"],
                "Consolidación OpenSees (mm)": point["Sc_mm"],
                "Total OpenSees (mm)": point["St_mm"],
                "Inmediato clásico (mm)": classic_components.get("Si_mm"),
                "Consolidación clásica (mm)": classic["settlement_at_time_mm"],
                "Total clásico (mm)": classic_components.get("St_mm"),
                "Presión de poros excedente máxima (kPa)": point.get("max_excess_pore_pressure_kPa"),
                "Cumple total ≤ 25 mm": abs(float(point["St_mm"])) <= float(payload["criteria"]["settlement_limit_mm"]),
            }
            for component, (label, _) in SETTLEMENT_COMPONENTS.items():
                difference = comparison.get(component, {})
                row[f"Diferencia absoluta · {label.lower()} (mm)"] = difference.get("absolute_error_mm")
                row[f"Diferencia relativa · {label.lower()} (%)"] = difference.get("relative_error_percent")
            rows.append(row)
    return pd.DataFrame(rows)


st.title("Asentamientos de cimentaciones · Taller P09")
available_years = analysis.get("evaluation_times_years", [1.0])
selected_year = float(st.segmented_control(
    "Tiempo de los resultados guardados",
    options=available_years,
    default=available_years[0],
    format_func=time_label,
    selection_mode="single", required=True,
    key="report_year",
))
selected_time = time_label(selected_year)
SC_OP_COL = f"Consolidación OpenSees a {selected_time} (mm)"
ST_OP_COL = f"Asentamiento total OpenSees a {selected_time} (mm)"
SC_CLASSIC_COL = f"Consolidación clásica a {selected_time} (mm)"
SI_CLASSIC_COL = "Asentamiento inmediato clásico (mm)"
ST_CLASSIC_COL = f"Asentamiento total clásico a {selected_time} (mm)"
st.caption(
    f"{payload['project']['name']} · {payload['project']['location']} · "
    f"OpenSeesPy {payload.get('software', {}).get('openseespy_version', 'u-p')} · "
    f"Resultados a {selected_time} · Carga de servicio"
)


def case_rows() -> pd.DataFrame:
    rows = []
    for case in cases:
        column = case["column"]
        footing = case["footing"]
        op = case.get("opensees", {})
        snapshot = opensees_at_time(case, selected_year)
        classic = classic_at_time(case, selected_year)
        classic_components = classic_settlements_at_time(case, selected_year)
        component_differences = comparison_at_time(case, selected_year)
        comparison = snapshot.get("comparison_classic_consolidation", {})
        converged = op.get("status") == "convergido" and bool(snapshot)
        rows.append({
            "Zapata": column["id"],
            "Posición": column["position"].capitalize(),
            "X (m)": column["x_m"],
            "Y (m)": column["y_m"],
            "Carga de servicio (kN)": column["Pserv_kN"],
            "B (m)": footing["B_m"],
            "L (m)": footing["L_m"],
            "q neta (kPa)": footing["q_neta_kPa"],
            "Estado OpenSees": "Convergió" if converged else "Sin respuesta válida",
            "Criterio St ≤ 25 mm": (
                "Cumple" if converged and abs(float(snapshot["St_mm"])) <= float(payload["criteria"]["settlement_limit_mm"])
                else "Supera" if converged else "Sin resultado OpenSees"
            ),
            "Asentamiento inmediato OpenSees (mm)": snapshot.get("Si_mm"),
            SC_OP_COL: snapshot.get("Sc_mm"),
            ST_OP_COL: snapshot.get("St_mm"),
            SC_CLASSIC_COL: classic.get("settlement_at_time_mm"),
            SI_CLASSIC_COL: classic_components.get("Si_mm"),
            ST_CLASSIC_COL: classic_components.get("St_mm"),
            "Diferencia absoluta del inmediato (mm)": component_differences.get("immediate", {}).get("absolute_error_mm"),
            "Diferencia relativa del inmediato (%)": component_differences.get("immediate", {}).get("relative_error_percent"),
            "Diferencia absoluta del total (mm)": component_differences.get("total", {}).get("absolute_error_mm"),
            "Diferencia relativa del total (%)": component_differences.get("total", {}).get("relative_error_percent"),
            "Diferencia absoluta de consolidación (mm)": comparison.get("absolute_error_mm"),
            "Diferencia relativa de consolidación (%)": comparison.get("relative_error_percent"),
            "Etapa fallida": op.get("failed_stage"),
        })
    return pd.DataFrame(rows)


results = case_rows()
time_results = time_comparison_rows()
component_results = component_comparison_rows()
selected_comparison = component_results[component_results["Tiempo (años)"] == selected_year].copy()
selected_comparison_summary = selected_comparison.groupby("Componente", sort=False).agg(**{
    "Media OpenSees (mm)": ("OpenSees (mm)", "mean"),
    "Media clásica (mm)": ("Clásico (mm)", "mean"),
    "Diferencia absoluta media (mm)": ("Diferencia absoluta (mm)", "mean"),
    "Diferencia relativa media (%)": ("Diferencia relativa (%)", "mean"),
}).reset_index()
valid_results = results[results["Estado OpenSees"] == "Convergió"].copy()
classic_sc = valid_results[SC_CLASSIC_COL].dropna()
mean_relative_error = valid_results["Diferencia relativa de consolidación (%)"].dropna()


def nearest_angular_pairs(frame: pd.DataFrame) -> pd.DataFrame:
    """Postprocess nearest valid supports; this is not a group-foundation run."""
    pairs: dict[tuple[str, str], dict] = {}
    for _, footing in frame.iterrows():
        others = frame[frame["Zapata"] != footing["Zapata"]]
        if others.empty:
            continue
        dx = others["X (m)"].astype(float) - float(footing["X (m)"])
        dy = others["Y (m)"].astype(float) - float(footing["Y (m)"])
        distances = (dx.pow(2) + dy.pow(2)).pow(0.5)
        if distances.empty:
            continue
        nearest_index = distances.idxmin()
        neighbor = others.loc[nearest_index]
        ids = tuple(sorted((str(footing["Zapata"]), str(neighbor["Zapata"]))))
        distance_m = float(distances.loc[nearest_index])
        differential_mm = abs(
            float(footing[ST_OP_COL])
            - float(neighbor[ST_OP_COL])
        )
        ratio = differential_mm / (distance_m * 1000.0) if distance_m > 0 else 0.0
        pairs[ids] = {
            "Par de apoyos": f"{ids[0]} – {ids[1]}",
            "Separación (m)": distance_m,
            "ΔSt OpenSees (mm)": differential_mm,
            "Distorsión angular": f"1/{(1.0 / ratio):.0f}" if ratio > 0 else "0",
            "Referencia 1/500": "Supera" if ratio > 1.0 / 500.0 else "Cumple",
            "valor_ratio": ratio,
        }
    return pd.DataFrame(pairs.values()).sort_values("valor_ratio", ascending=False) if pairs else pd.DataFrame()


angular_results = nearest_angular_pairs(valid_results)

if analysis.get("status") == "en_proceso":
    st.warning("El lote de análisis sigue en ejecución. Recargue esta página para ver las zapatas que ya terminaron.")
elif failed:
    st.warning(
        f"OpenSees convergió en {len(successful)} de {len(cases)} zapatas. "
        "Los casos sin convergencia se conservan como tales y no reciben valores de asentamiento."
    )

tabs = st.tabs([
    "Resumen", "Resultados por zapata", "Comparación", "Modelo y decisiones",
    "Preguntas orientadoras", "Actividades del taller",
    "Horizontes de tiempo",
])

with tabs[0]:
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Zapatas en el taller", f"{len(cases)}")
    k2.metric("OpenSees válidos", f"{len(successful)} / {len(cases)}")
    k3.metric(
        f"Asentamiento total máximo · {selected_time}",
        f"{valid_results[ST_OP_COL].max():.1f} mm" if not valid_results.empty else "—",
    )
    k4.metric(
        "Diferencia media de consolidación",
        f"{mean_relative_error.mean():.1f}%" if not mean_relative_error.empty else "—",
    )
    if not valid_results.empty:
        passing = int((valid_results[ST_OP_COL].abs() <= float(payload["criteria"]["settlement_limit_mm"])).sum())
        st.caption(f"A {selected_time}, {passing} de {len(valid_results)} corridas convergidas cumplen el criterio de asentamiento total ≤ {payload['criteria']['settlement_limit_mm']:.0f} mm.")

    if not valid_results.empty:
        with st.container(border=True):
            st.subheader("Respuesta de las zapatas")
            components = valid_results[[
                "Zapata", "Asentamiento inmediato OpenSees (mm)",
                SC_OP_COL,
            ]].melt(
                id_vars="Zapata", var_name="Componente", value_name="Asentamiento (mm)"
            )
            components["Componente"] = components["Componente"].map({
                "Asentamiento inmediato OpenSees (mm)": "Inmediato · OpenSees",
                SC_OP_COL: "Por consolidación · OpenSees",
            })
            chart = alt.Chart(components).mark_bar().encode(
                x=alt.X("Zapata:N", sort=None, title="Columna"),
                y=alt.Y("Asentamiento (mm):Q", title="Asentamiento (mm)"),
                color=alt.Color("Componente:N", scale=alt.Scale(
                    domain=["Inmediato · OpenSees", "Por consolidación · OpenSees"],
                    range=["#19a7a0", "#f0a43a"],
                )),
                xOffset="Componente:N",
                tooltip=["Zapata:N", "Componente:N", alt.Tooltip("Asentamiento (mm):Q", format=".2f")],
            ).properties(height=350)
            st.altair_chart(chart, alt="Componentes inmediato y por consolidación del asentamiento OpenSees por zapata")
            st.caption(f"El asentamiento total a {selected_time} es la suma de los dos componentes de esta misma historia u-p.")

        with st.container(border=True):
            st.subheader("Distribución en planta")
            plan = valid_results.rename(columns={
                "X (m)": "X", "Y (m)": "Y",
                ST_OP_COL: "Asentamiento total (mm)",
                "Carga de servicio (kN)": "Pserv (kN)",
            })
            points = alt.Chart(plan).mark_circle(stroke="white", strokeWidth=0.6).encode(
                x=alt.X("X:Q", title="Coordenada X (m)"),
                y=alt.Y("Y:Q", title="Coordenada Y (m)"),
                size=alt.Size("Pserv (kN):Q", title="Carga de servicio (kN)", scale=alt.Scale(range=[70, 700])),
                color=alt.Color("Asentamiento total (mm):Q", title="Asentamiento total (mm)", scale=alt.Scale(scheme="redyellowblue", reverse=True)),
                tooltip=["Zapata:N", "X:Q", "Y:Q", "Pserv (kN):Q", "Asentamiento total (mm):Q"],
            ).properties(height=420)
            st.altair_chart(points, alt=f"Ubicación de columnas y asentamiento total OpenSees a {selected_time}")
            st.caption("El tamaño del símbolo representa Pserv y su color representa el asentamiento total. Cada zapata se analizó de forma independiente.")

    if successful:
        with st.container(border=True):
            st.subheader("Evolución de la consolidación OpenSees")
            histories = []
            for case in successful:
                name = case["column"]["id"]
                history = case["opensees"].get("history", [])
                if not history:
                    continue
                frame = pd.DataFrame(history)
                frame = frame[["time_years", "Sc_UP_mm"]].apply(pd.to_numeric, errors="coerce").dropna()
                frame = frame[(frame["time_years"] > 0) & np.isfinite(frame["Sc_UP_mm"])].sort_values("time_years")
                frame = frame.groupby("time_years", as_index=False)["Sc_UP_mm"].mean()
                if len(frame) >= 2:
                    histories.append((name, frame["time_years"].to_numpy(), frame["Sc_UP_mm"].to_numpy()))

            if histories:
                time_end = max(float(analysis.get("time_years", 1.0)), 1e-8)
                time_start = min(1.0 / 365.25, time_end)
                time_grid = np.unique(np.concatenate((
                    np.geomspace(time_start, time_end, 180),
                    np.asarray(available_years, dtype=float),
                )))
                interpolated = np.vstack([
                    np.interp(time_grid, times, settlement)
                    for _, times, settlement in histories
                ])
                median = np.median(interpolated, axis=0)
                summary_df = pd.DataFrame({
                    "Tiempo (años)": time_grid,
                    "P10 (mm)": np.percentile(interpolated, 10, axis=0),
                    "Mediana (mm)": median,
                    "P90 (mm)": np.percentile(interpolated, 90, axis=0),
                })
                line_data = pd.DataFrame([
                    {"Zapata": name, "Tiempo (años)": t, "Consolidación (mm)": value}
                    for (name, _, _), values in zip(histories, interpolated)
                    for t, value in zip(time_grid, values)
                ])
                x_ticks = [1 / 365.25, 7 / 365.25, 1 / 12, 0.25, 1, 5, 10, 20]
                x_ticks = sorted(set(tick for tick in x_ticks if time_start <= tick <= time_end))
                x_scale = alt.Scale(type="log", domain=[time_start, time_end])
                x_axis = alt.Axis(
                    values=x_ticks, labelAngle=0, labelOverlap=True, titlePadding=14,
                    labelExpr="datum.value < 0.003 ? '1 día' : datum.value < 0.02 ? '1 semana' : datum.value < 0.09 ? '1 mes' : datum.value < 0.3 ? '3 meses' : format(datum.value, '.0f')",
                )

                band = alt.Chart(summary_df).mark_area(color="#55aaa0", opacity=0.2).encode(
                    x=alt.X("Tiempo (años):Q", scale=x_scale, axis=x_axis),
                    y=alt.Y("P10 (mm):Q", title="Asentamiento por consolidación (mm)", scale=alt.Scale(domainMin=0)),
                    y2="P90 (mm):Q",
                    tooltip=[alt.Tooltip("Tiempo (años):Q", format=".3g"), alt.Tooltip("P10 (mm):Q", format=".2f"), alt.Tooltip("P90 (mm):Q", format=".2f")],
                )
                all_curves = alt.Chart(line_data).mark_line(opacity=0.13, strokeWidth=1).encode(
                    x=alt.X("Tiempo (años):Q", scale=x_scale, axis=x_axis),
                    y=alt.Y("Consolidación (mm):Q", title="Asentamiento por consolidación (mm)", scale=alt.Scale(domainMin=0)),
                    detail="Zapata:N",
                    order=alt.Order("Tiempo (años):Q"),
                    color=alt.value("#278f87"),
                    tooltip=["Zapata:N", alt.Tooltip("Tiempo (años):Q", format=".3g"), alt.Tooltip("Consolidación (mm):Q", format=".2f")],
                )
                median_line = alt.Chart(summary_df).mark_line(color="#dc861c", strokeWidth=3).encode(
                    x=alt.X("Tiempo (años):Q", scale=x_scale, axis=x_axis),
                    y=alt.Y("Mediana (mm):Q", scale=alt.Scale(domainMin=0)),
                    tooltip=[alt.Tooltip("Tiempo (años):Q", format=".3g"), alt.Tooltip("Mediana (mm):Q", format=".2f")],
                )
                st.altair_chart((band + all_curves + median_line).properties(height=390), alt="Evolución de consolidación OpenSees con curvas por zapata, mediana común e intervalo percentil 10 a 90")
                final_median = float(median[-1])
                st.caption(f"Cada línea tenue es una zapata convergida ({len(histories)} casos). La línea destacada es la mediana sobre tiempos comunes; la banda muestra los percentiles 10–90. A {time_label(time_end)}, la mediana es {final_median:.2f} mm. Se muestra desde un día después de aplicar la carga, en escala logarítmica.")

with tabs[1]:
    st.subheader("Datos y respuesta de cada zapata")
    display_cols = [
        "Zapata", "Posición", "X (m)", "Y (m)", "Carga de servicio (kN)",
            "B (m)", "L (m)", "q neta (kPa)", "Estado OpenSees", "Criterio St ≤ 25 mm",
        "Asentamiento inmediato OpenSees (mm)",
        SC_OP_COL,
        ST_OP_COL,
    ]
    st.dataframe(
        results[display_cols].style.format({
            "X (m)": "{:.2f}", "Y (m)": "{:.2f}",
            "Carga de servicio (kN)": "{:.0f}", "B (m)": "{:.2f}", "L (m)": "{:.2f}",
            "q neta (kPa)": "{:.1f}",
            "Asentamiento inmediato OpenSees (mm)": "{:.2f}",
            SC_OP_COL: "{:.2f}",
            ST_OP_COL: "{:.2f}",
        }, na_rep="—"),
        hide_index=True,
        width="stretch",
        alt="Tabla de geometría, cargas y asentamientos OpenSees de todas las zapatas del taller",
    )
    if failed:
        st.subheader("Casos que no convergieron")
        failure_rows = []
        for case in failed:
            op = case["opensees"]
            failure_rows.append({
                "Zapata": case["column"]["id"],
                "Etapa": op.get("failed_stage", "No identificada"),
                "Diagnóstico": str(op.get("error", "Sin detalle" )).split(" Etapas completadas:")[0][:480],
                SC_CLASSIC_COL: classic_at_time(case, selected_year).get("settlement_at_time_mm"),
            })
        st.dataframe(
            pd.DataFrame(failure_rows), hide_index=True, width="stretch",
            alt="Diagnóstico de zapatas sin respuesta válida de OpenSees",
        )
        st.caption("La fila clásica se conserva como referencia independiente. No se estiman Si, Sc ni St OpenSees para una corrida fallida.")
    if not angular_results.empty:
        st.subheader("Revisión diferencial entre apoyos vecinos")
        visible_pairs = angular_results.drop(columns=["valor_ratio"])
        st.dataframe(
            visible_pairs.style.format({
                "Separación (m)": "{:.2f}", "ΔSt OpenSees (mm)": "{:.2f}",
            }),
            hide_index=True,
            width="stretch",
            alt="Diferencia de asentamiento y distorsión angular aproximada entre apoyos vecinos",
        )
        st.caption(
            "Estimación geométrica posterior a corridas independientes: compara St en columnas vecinas. "
            "No incluye interacción, rigidez de vigas ni compatibilidad de una cimentación conectada, por lo que es una revisión orientativa del criterio 1/500."
        )

with tabs[2]:
    st.subheader(f"Comparación de los tres asentamientos · {selected_time}")
    st.markdown(
        "Se compara **inmediato con inmediato**, **consolidación con consolidación** y **total con total**, "
        "usando los mismos B, L, desplante, carga de servicio y tiempo. Cada método forma su propio total: "
        "asentamiento inmediato más asentamiento por consolidación."
    )
    with st.expander("¿Cómo se obtiene la referencia clásica y cómo se calcula la diferencia?"):
        st.markdown(
            "**Inmediato clásico.** La zapata se idealiza como la misma franja infinita 2D con presión neta uniforme que en OpenSees. "
            "Se integra la deformación bajo el ancho B con el módulo confinado del material usado por la corrida.\n\n"
            "**Consolidación clásica.** Conserva la compresión Cc/Cs, e₀ y OCR, y resuelve la difusión vertical en una columna estratificada. "
            "Usa las mismas permeabilidades de las capas y sus módulos confinados linealizados para obtener una difusividad equivalente; "
            "la presión excedente es cero en el nivel freático y la condición inferior sigue el drenaje del modelo. "
            "Esta equivalencia linealiza la rapidez; no convierte la ley Cc/Cs en BoundingCamClay.\n\n"
            "**Total clásico.** Suma exclusivamente esos dos resultados clásicos.\n\n"
            "OpenSees obtiene sus componentes de la historia u-p: el inmediato es el desplazamiento durante la rampa "
            "y puede incluir plasticidad; la consolidación es el incremento posterior. La referencia clásica y OpenSees "
            "comparten geometría 2D, presión, perfil, permeabilidad, nivel freático y borde hidráulico. Las leyes "
            "constitutivas siguen siendo distintas, por lo que los resultados pueden diferir."
        )
        st.latex(r"s_{\mathrm{total,clásico}}(t)=s_{\mathrm{inmediato,clásico}}+s_{\mathrm{consolidación,clásico}}(t)")
        st.latex(r"\Delta s=s_{\mathrm{OpenSees}}-s_{\mathrm{clásico}},\qquad e_{\mathrm{abs}}=|\Delta s|,\qquad e_{\mathrm{rel}}=100\frac{|\Delta s|}{|s_{\mathrm{clásico}}|}")
        st.caption("El denominador es el valor clásico del mismo componente. Con referencia cero, el porcentaje se muestra como no definido. Las diferencias no son errores frente a mediciones de campo.")
    if not selected_comparison.empty:
        with st.container(horizontal=True):
            for label, _ in SETTLEMENT_COMPONENTS.values():
                component = selected_comparison[selected_comparison["Componente"] == label]
                st.metric(
                    f"Diferencia relativa media · {label.lower()}",
                    f"{component['Diferencia relativa (%)'].mean():.1f}%", border=True,
                    help="Promedio de las diferencias relativas absolutas por zapata respecto al clásico del mismo componente.",
                )
        with st.expander("¿Por qué un total parecido puede tener componentes muy diferentes?"):
            st.markdown(
                "La diferencia firmada del total es la suma de las diferencias firmadas del inmediato y de la consolidación. "
                "Un inmediato mayor en OpenSees puede compensar una consolidación menor. Por eso un porcentaje pequeño "
                "en el total no demuestra que las etapas o las curvas temporales coincidan; se deben revisar las tres comparaciones."
            )
            example = selected_comparison[selected_comparison["Zapata"] == "C4"]
            if len(example) == 3:
                signed = example.set_index("Componente")["Diferencia firmada (mm)"]
                st.markdown(
                    f"**C4 a {selected_time}:** diferencia del inmediato {signed['Asentamiento inmediato']:+.3f} mm "
                    f"más diferencia de consolidación {signed['Asentamiento por consolidación']:+.3f} mm "
                    f"da una diferencia total de {signed['Asentamiento total']:+.3f} mm."
                )
        compare_tabs = st.tabs([label for label, _ in SETTLEMENT_COMPONENTS.values()])
        for panel, (label, _) in zip(compare_tabs, SETTLEMENT_COMPONENTS.values()):
            with panel:
                component = selected_comparison[selected_comparison["Componente"] == label].copy()
                bars_data = component.melt(
                    id_vars="Zapata", value_vars=["OpenSees (mm)", "Clásico (mm)"],
                    var_name="Método", value_name="Asentamiento (mm)",
                )
                bars_data["Método"] = bars_data["Método"].map({
                    "OpenSees (mm)": "OpenSees u-p", "Clásico (mm)": "Clásico independiente",
                })
                bars = alt.Chart(bars_data).mark_bar().encode(
                    x=alt.X("Zapata:N", sort=list(component["Zapata"]), title="Zapata", axis=alt.Axis(labelAngle=-45)),
                    y=alt.Y("Asentamiento (mm):Q", title=f"{label} (mm)"),
                    xOffset="Método:N",
                    color=alt.Color("Método:N", scale=alt.Scale(
                        domain=["OpenSees u-p", "Clásico independiente"], range=["#168e86", "#dc861c"],
                    ), legend=alt.Legend(orient="top", direction="horizontal")),
                    tooltip=["Zapata:N", "Método:N", alt.Tooltip("Asentamiento (mm):Q", format=".3f")],
                ).properties(height=330)
                st.altair_chart(bars, alt=f"{label} por OpenSees y por cálculo clásico de las 24 zapatas a {selected_time}")
                errors = alt.Chart(component.dropna(subset=["Diferencia relativa (%)"])).mark_bar(color="#cf7666").encode(
                    x=alt.X("Zapata:N", sort=list(component["Zapata"]), axis=alt.Axis(labelAngle=-45)),
                    y=alt.Y("Diferencia relativa (%):Q", title=f"Diferencia relativa del {label.lower()} (%)"),
                    tooltip=["Zapata:N", alt.Tooltip("Diferencia relativa (%):Q", format=".1f")],
                ).properties(height=220)
                st.altair_chart(errors, alt=f"Diferencia relativa respecto al clásico para {label.lower()}")
                st.dataframe(
                    component.drop(columns=["Tiempo (años)", "Componente"]).style.format({
                        "OpenSees (mm)": "{:.3f}", "Clásico (mm)": "{:.3f}",
                        "Diferencia firmada (mm)": "{:+.3f}", "Diferencia absoluta (mm)": "{:.3f}",
                        "Diferencia relativa (%)": "{:.1f}%",
                    }, na_rep="—"), hide_index=True, width="stretch",
                    alt=f"Tabla de {label.lower()}, diferencia absoluta y porcentaje para cada zapata a {selected_time}",
                )
        st.download_button(
            "Descargar comparación de los tres asentamientos (CSV)",
            selected_comparison.to_csv(index=False).encode("utf-8-sig"),
            file_name=f"P09_comparacion_tres_asentamientos_{selected_year:g}_anos.csv", mime="text/csv",
        )
    else:
        st.info("Este JSON aún no contiene la comparación completa. Actualice las referencias clásicas con generar_resultados_p09.py --refresh-references.")

with tabs[3]:
    st.subheader("Qué se modeló y por qué")
    c4_case = next((case for case in cases if case["column"]["id"] == "C4"), None)
    c4_width = float(c4_case["footing"]["B_m"]) if c4_case else 2.8
    c4_depth = float(c4_case.get("opensees", {}).get("domain_depth_m", payload["project"]["exploration_depth_m"] - analysis["embedment_m"])) if c4_case else float(payload["project"]["exploration_depth_m"] - analysis["embedment_m"])
    m1, m2, m3 = st.columns(3)
    m1.metric("Dominio representativo C4", f"{6 * c4_width:.1f} × {c4_depth:.1f} m", help="Ancho × profundidad; cada zapata tiene su propio dominio proporcional a B.")
    m2.metric("Profundidad explorada", f"{float(payload['project']['exploration_depth_m']):.0f} m")
    m3.metric("Nivel freático", f"{analysis['groundwater_depth_m']:.2f} m bajo terreno")

    with st.expander("¿Por qué se usa una malla 2D u-p con 9_4_QuadUP?", expanded=True):
        st.markdown(
            "**Propósito.** Representar la deformación vertical y el drenaje transitorio del suelo bajo una zapata. "
            "La idealización es una franja de deformación plana: conserva la variación vertical y una sección transversal, "
            "y reduce el costo frente a un modelo tridimensional. No reproduce los efectos finitos de la planta rectangular ni la interacción entre zapatas. "
            "El elemento `9_4_QuadUP` tiene nueve nodos y acopla desplazamientos del esqueleto con presión de poros en los nodos de esquina; "
            "los cinco nodos auxiliares poseen dos grados de libertad mecánicos. La malla concentra tres elementos bajo el ancho B y crece hacia los laterales."
        )
        if c4_case:
            x_coords, depths, domain_width = build_mesh_coordinates(
                width_m=c4_width,
                embedment_m=float(analysis["embedment_m"]),
                exploration_depth_m=float(payload["project"]["exploration_depth_m"]),
                groundwater_depth_m=float(analysis["groundwater_depth_m"]),
                strata=payload["strata"],
                max_element_height_m=float(analysis["max_element_height_m"]),
                elements_under_footing=3,
                domain_width_factor=float(analysis["domain_width_factor"]),
            )
            auxiliary_nodes, _ = build_9_4_quadup_connectivity(x_coords, depths)
            mesh_records = []
            for j, depth_m in enumerate(depths):
                for i, x_m in enumerate(x_coords):
                    side = i in (0, len(x_coords) - 1)
                    bottom = j == len(depths) - 1
                    restraint = "ux=0 y uy=0" if side and bottom else "ux=0" if side else "uy=0" if bottom else "sin restricción mecánica"
                    mesh_records.append({
                        "x_m": float(x_m), "depth_m": float(depth_m),
                        "Nodos": "Esquina · 3 GDL (ux, uy, p)",
                        "Condición mecánica": restraint,
                    })
            for _, x_m, y_m, _ in auxiliary_nodes:
                side = abs(float(x_m) - float(x_coords[0])) < 1e-9 or abs(float(x_m) - float(x_coords[-1])) < 1e-9
                bottom = abs(-float(y_m) - float(depths[-1])) < 1e-9
                restraint = "ux=0 y uy=0" if side and bottom else "ux=0" if side else "uy=0" if bottom else "sin restricción mecánica"
                mesh_records.append({
                    "x_m": float(x_m), "depth_m": -float(y_m),
                    "Nodos": "Borde/centro · 2 GDL (ux, uy)",
                    "Condición mecánica": restraint,
                })
            mesh_nodes = pd.DataFrame(mesh_records)
            mesh_lines = []
            for index, x_m in enumerate(x_coords):
                mesh_lines.extend([
                    {"line_id": f"vertical-{index}", "x_m": float(x_m), "depth_m": float(depths[0])},
                    {"line_id": f"vertical-{index}", "x_m": float(x_m), "depth_m": float(depths[-1])},
                ])
            for index, depth_m in enumerate(depths):
                mesh_lines.extend([
                    {"line_id": f"horizontal-{index}", "x_m": float(x_coords[0]), "depth_m": float(depth_m)},
                    {"line_id": f"horizontal-{index}", "x_m": float(x_coords[-1]), "depth_m": float(depth_m)},
                ])
            strata_palette = ["#fef3c7", "#dcfce7", "#ede9fe", "#dbeafe", "#fee2e2"]
            strata_bands = []
            for layer in payload["strata"]:
                top_depth = max(float(depths[0]), float(layer["top_m"]) - float(analysis["embedment_m"]))
                bottom_depth = min(float(depths[-1]), float(layer["bottom_m"]) - float(analysis["embedment_m"]))
                if bottom_depth <= top_depth:
                    continue
                strata_bands.append({
                    "x1": float(x_coords[0]),
                    "x2": float(x_coords[-1]),
                    "top_depth": top_depth,
                    "bottom_depth": bottom_depth,
                    "Estrato": f"{layer['name']} · {layer['uscs']}",
                    "Descripción": layer.get("description", ""),
                })
            strata_domain = [band["Estrato"] for band in strata_bands]
            strata_colors = strata_palette[:len(strata_domain)]
            strata_chart = alt.Chart(pd.DataFrame(strata_bands)).mark_rect(opacity=0.58, stroke="#ffffff", strokeWidth=1.2).encode(
                x=alt.X("x1:Q", scale=alt.Scale(domain=[float(x_coords[0]), float(x_coords[-1])])),
                x2="x2:Q",
                y=alt.Y("top_depth:Q", scale=alt.Scale(reverse=True, domain=[float(depths[0]), float(depths[-1])])),
                y2="bottom_depth:Q",
                color=alt.Color("Estrato:N", title="Estratos", scale=alt.Scale(domain=strata_domain, range=strata_colors), legend=alt.Legend(
                    orient="bottom", direction="horizontal", columns=3, titleFontSize=12,
                    labelFontSize=11, symbolType="square", symbolSize=110, padding=8,
                    rowPadding=4, columnPadding=16,
                )),
                tooltip=["Estrato:N", "Descripción:N", "top_depth:Q", "bottom_depth:Q"],
            )
            base_chart = alt.Chart(pd.DataFrame(mesh_lines)).mark_line(color="#94a3b8", opacity=0.72, strokeWidth=0.85).encode(
                x=alt.X("x_m:Q", title="Ancho del dominio (m)", scale=alt.Scale(domain=[float(x_coords[0]), float(x_coords[-1])])),
                y=alt.Y("depth_m:Q", title="Profundidad bajo la base (m)", scale=alt.Scale(reverse=True, domain=[float(depths[0]), float(depths[-1])])),
                detail="line_id:N",
            )
            node_chart = alt.Chart(mesh_nodes).mark_point(filled=True, size=22, stroke="white", strokeWidth=0.65, opacity=0.9).encode(
                x=alt.X("x_m:Q", scale=alt.Scale(domain=[float(x_coords[0]), float(x_coords[-1])])),
                y=alt.Y("depth_m:Q", scale=alt.Scale(reverse=True, domain=[float(depths[0]), float(depths[-1])])),
                color=alt.Color("Nodos:N", title="Tipo de nodo", scale=alt.Scale(
                    domain=["Esquina · 3 GDL (ux, uy, p)", "Borde/centro · 2 GDL (ux, uy)"],
                    range=["#087f8c", "#d97706"],
                ), legend=None),
                shape=alt.Shape("Nodos:N", title="Tipo de nodo", scale=alt.Scale(
                    domain=["Esquina · 3 GDL (ux, uy, p)", "Borde/centro · 2 GDL (ux, uy)"],
                    range=["circle", "square"],
                )),
                tooltip=["x_m:Q", "depth_m:Q", "Nodos:N", "Condición mecánica:N"],
            )
            footprint = alt.Chart(pd.DataFrame([{"x1": -c4_width / 2, "x2": c4_width / 2, "depth1": 0.0, "depth2": max(float(depths[1]) * 0.10, 0.08)}])).mark_rect(color="#e76f51", opacity=0.9).encode(
                x=alt.X("x1:Q", scale=alt.Scale(domain=[float(x_coords[0]), float(x_coords[-1])])), x2="x2:Q",
                y=alt.Y("depth1:Q", scale=alt.Scale(reverse=True, domain=[float(depths[0]), float(depths[-1])])), y2="depth2:Q",
            )
            water_line = alt.Chart(pd.DataFrame([{"depth_m": max(0.0, float(analysis["groundwater_depth_m"]) - float(analysis["embedment_m"]))}])).mark_rule(color="#0284c7", strokeDash=[8, 4], strokeWidth=2.2).encode(
                y=alt.Y("depth_m:Q", scale=alt.Scale(reverse=True, domain=[float(depths[0]), float(depths[-1])])),
            )
            side_supports = alt.Chart(pd.DataFrame([{"x_m": float(x_coords[0])}, {"x_m": float(x_coords[-1])}])).mark_rule(color="#7c3aed", strokeDash=[5, 3], strokeWidth=2, opacity=0.9).encode(
                x=alt.X("x_m:Q", scale=alt.Scale(domain=[float(x_coords[0]), float(x_coords[-1])])),
            )
            base_support = alt.Chart(pd.DataFrame([{"depth_m": float(depths[-1])}])).mark_rule(color="#dc2626", strokeWidth=2.2, opacity=0.9).encode(
                y=alt.Y("depth_m:Q", scale=alt.Scale(reverse=True, domain=[float(depths[0]), float(depths[-1])])),
            )
            st.altair_chart(
                (strata_chart + base_chart + side_supports + base_support + footprint + water_line + node_chart).properties(
                    width=680, height=620, background="#ffffff",
                ).resolve_scale(color="independent").configure_view(
                    stroke="#dbe3eb", strokeWidth=1,
                ).configure_axis(
                    labelColor="#334155", titleColor="#0f172a", gridColor="#e9eef3",
                    domainColor="#94a3b8", tickColor="#94a3b8",
                    labelFontSize=12, titleFontSize=13, titleFontWeight=600,
                ).configure_legend(
                    labelColor="#334155", titleColor="#0f172a",
                    labelFontSize=11, titleFontSize=12, symbolSize=80,
                    padding=10, rowPadding=6,
                ),
                width="content",
                alt="Malla OpenSees 9_4_QuadUP del caso C4 con nodos, grados de libertad, apoyos y nivel freático",
            )
            st.caption(
                f"C4: {len(mesh_nodes):,} nodos (incluye nodos auxiliares del elemento), "
                f"{c4_case['opensees'].get('elements', '—')} elementos, dominio 6B={domain_width:.2f} m. "
                "El fondo distingue los estratos (profundidad medida desde la base). Los laterales morados fijan ux; la base roja fija uy; la línea azul punteada marca el nivel freático. Los nodos turquesa tienen ux, uy y presión de poros; los dorados tienen ux y uy."
            )
        st.markdown(
            "**Apoyos.** Los laterales restringen el movimiento horizontal; la base restringe el vertical. "
            "No se colocan apoyos intermedios dentro del perfil. El caso de este conjunto usa drenaje simple en la cara superior; "
                "la condición hidráulica se aplica a la presión de poros y no agrega apoyos mecánicos. En los nodos de esquina se resuelven ux, uy y p; "
                "los nodos de borde y centro del `9_4_QuadUP` resuelven ux y uy."
        )

    with st.expander("¿Por qué se eligió cada material?", expanded=True):
        st.markdown(
            "Las arcillas CL/CH E1–E3 se representan con **BoundingCamClay** porque el modelo admite OCR y endurecimiento asociado a la historia de esfuerzos. "
            "E4 (ML) y E5 (SP) se representan con **ElasticIsotropic** como aproximación lineal para materiales que no dominan la consolidación primaria del ejemplo. "
            "El análisis u-p usa los parámetros hidráulicos de P09 y sigue las etapas geostática, equilibrio plástico, carga de servicio y consolidación transitoria."
        )
        st.markdown(
            "**Límites de datos.** P09 entrega propiedades índice y parámetros de suelo, pero no curvas triaxiales CID para calibrar BCC. "
            "Por eso se usan CID sintéticos: la resistencia objetivo deriva de c′/φ′ del taller y las deformaciones de pico se suponen. "
            "Los parámetros faltantes son propuestas de prototipo, no mediciones ni calibración experimental."
        )

    with st.expander("¿Por qué las dimensiones de zapata vienen de Terzaghi?", expanded=True):
        st.markdown(
            "La guía define cargas y ubicación de columnas, pero no entrega B y L. Para fijar el caso del dashboard se adoptó una zapata cuadrada y se buscó "
            "el primer ancho en incrementos de 0.05 m que cumple la capacidad portante neta admisible de Terzaghi con carga Pserv y FS=3, a Df=1.30 m, "
            "con un ancho mínimo constructivo de 1.20 m asumido para el prototipo (P09 no especifica B y L). "
            "Esta fórmula se usa solo para escoger la geometría que recibe cada corrida. No calcula ni corrige asentamientos OpenSees, y su cumplimiento "
            "no es una validación del BCC ni del asentamiento."
        )

    with st.expander("¿Cómo se separan asentamiento inmediato y consolidación?", expanded=True):
        st.markdown(
            "**OpenSees usa una sola historia acoplada:** el asentamiento inmediato es el incremento de desplazamiento durante la rampa de carga; "
            "la consolidación es el incremento adicional durante la disipación de presión de poros; el total en cada tiempo se obtiene de la respuesta de esa corrida. "
            "La referencia clásica usa la misma franja 2D y los módulos confinados de los materiales OpenSees para el inmediato; "
            "conserva Cc/Cs, e₀ y OCR para la compresión y deriva la difusividad de la permeabilidad y rigidez de la corrida. "
            "Cada método suma sus propios componentes para formar su total. La comparación se hace por separado para inmediato, consolidación y total."
        )

    with st.expander("Estratigrafía P09 y propiedades usadas", expanded=False):
        strata_frame = pd.DataFrame(payload.get("strata", []))
        cols = [name for name in [
            "name", "uscs", "top_m", "bottom_m", "gamma_kn_m3", "gamma_sat_kn_m3",
            "E_mpa", "nu", "Cc", "Cs", "e0", "OCR", "cv_m2_year", "k_m_s",
        ] if name in strata_frame.columns]
        strata_frame = strata_frame[cols].rename(columns={
            "name": "Estrato", "uscs": "USCS", "top_m": "Inicio (m)", "bottom_m": "Fin (m)",
            "gamma_kn_m3": "γ natural (kN/m³)", "gamma_sat_kn_m3": "γ sat. (kN/m³)",
            "E_mpa": "E (MPa)", "nu": "ν", "Cc": "Cc", "Cs": "Cs", "e0": "e₀",
            "OCR": "OCR", "cv_m2_year": "cv tabulado/original (m²/año)", "k_m_s": "k (m/s)",
        })
        st.dataframe(strata_frame, hide_index=True, width="stretch", alt="Propiedades de los estratos geotécnicos del taller P09")
        cv_equiv = next((case.get("classic_equivalent_cv_m2_year", {}) for case in successful if case.get("classic_equivalent_cv_m2_year")), {})
        if cv_equiv:
            st.markdown("**Difusividad equivalente usada en la comparación clásica**")
            st.dataframe(pd.DataFrame([
                {"Estrato": layer, "cv equivalente (m²/año)": value}
                for layer, value in cv_equiv.items()
            ]).style.format({"cv equivalente (m²/año)": "{:.3g}"}), hide_index=True, width="stretch",
                alt="Difusividad de referencia derivada de la permeabilidad y el módulo confinado de los materiales OpenSees")
            st.caption("El cv tabulado/original se conserva como dato del perfil. La comparación alineada obtiene su difusividad de k y del módulo confinado de cada material OpenSees.")

    with st.expander("Supuestos CID sintéticos y parámetros BCC usados", expanded=False):
        bcc_rows = []
        seen = set()
        for case in successful:
            for item in case["opensees"].get("bounding_cam_clay_parameters", []):
                key = (item.get("layer"), item.get("saturated"))
                if key not in seen:
                    bcc_rows.append(item)
                    seen.add(key)
        if bcc_rows:
            st.dataframe(pd.DataFrame(bcc_rows), hide_index=True, width="stretch", alt="Parámetros BoundingCamClay extraídos de las corridas OpenSees")
        st.markdown(
            "La tabla mezcla **entradas del material OpenSees**, **objetivos de los ensayos sintéticos** y **diagnósticos derivados**. "
            "Solo las entradas del primer grupo se pasan al comando `nDMaterial BoundingCamClay`; los valores CID y diagnósticos ayudan a definir o revisar esas entradas."
        )
        st.markdown("**Cómo leer las columnas de identificación**")
        st.markdown(
            "`layer` identifica el estrato. `saturated` indica si esa zona está bajo el nivel freático; el estrato puede aparecer en ambas condiciones. "
            "`rho` es densidad de masa (Mg/m³ en el sistema kN–m–s), calculada como γ/9.81."
        )
        with st.expander("Entradas que OpenSees recibe en BoundingCamClay", expanded=False):
            st.markdown(
                "- **`C` — forma de las superficies:** relación de ejes de las superficies elipsoidales de carga y de contorno; sin unidades. "
                "Se estima con los CID sintéticos; C=1 produce superficies esféricas.\n"
                "- **`bulkMod_kpa` — módulo volumétrico inicial:** rigidez elástica ante cambios de volumen; kPa.\n"
                "- **`OCR` — razón de sobreconsolidación:** máximo esfuerzo efectivo pasado dividido por el actual; sin unidades. "
                "Controla la posición relativa de las superficies y se toma de P09.\n"
                "- **`mu_o_kpa` — módulo de corte inicial μ₀:** rigidez elástica frente a distorsión por corte; kPa, estimado desde E y ν.\n"
                "- **`alpha` — dependencia de presión de los módulos:** regula cuánto varía la rigidez elástica con la presión media; sin unidades. "
                "α=0 mantiene μ constante y desacopla las respuestas elásticas volumétrica y desviadora.\n"
                "- **`lambda` — compresibilidad virgen λ:** pendiente de volumen específico frente a ln(p′) durante compresión virgen; sin unidades. "
                "Se aproxima como Cc/ln(10) usando el Cc de P09.\n"
                "- **`h_kpa` — endurecimiento plástico:** controla la evolución de la rigidez plástica dentro de la superficie de contorno; kPa. "
                "Se propone con la mediana de q pico/εa pico de CID sintéticos.\n"
                "- **`m` — exponente de endurecimiento:** define la forma de la ley de endurecimiento; sin unidades. m=0 representa endurecimiento lineal en este prototipo."
            )
        with st.expander("Resultados del ajuste CID sintético (no son entradas directas)", expanded=False):
            st.markdown(
                "- **`phi_fit_synthetic_deg` — fricción equivalente:** ángulo obtenido al ajustar resistencia objetivo frente a confinamiento en los CID sintéticos; grados.\n"
                "- **`cohesion_fit_synthetic_kpa` — cohesión aparente equivalente:** intercepto del mismo ajuste lineal; kPa. "
                "No se introduce como cohesión directa en BoundingCamClay.\n"
                "- **`h_secant_median_kpa` — módulo secante mediano:** mediana de q pico/εa pico de los ensayos sintéticos; kPa. "
                "Es la base usada para proponer h, no un resultado de laboratorio."
            )
        with st.expander("Diagnósticos y estimaciones del estado inicial", expanded=False):
            st.markdown(
                "- **`kappa_derived` — índice de recomprensión κ:** pendiente de descarga–recarga del modelo, estimada como Cs/ln(10); sin unidades. "
                "Se muestra para documentar la derivación, no se pasa como argumento independiente a BCC.\n"
                "- **`bulk_from_Cs_kpa` — módulo volumétrico desde Cs:** estimación p′₀/κ; kPa.\n"
                "- **`bulk_from_E_nu_kpa` — módulo volumétrico desde E y ν:** estimación elástica E/[3(1−2ν)]; kPa.\n"
                "- **`K0_reference` — coeficiente lateral de esfuerzo efectivo:** razón horizontal/vertical adoptada para el estado inicial; sin unidades. "
                "Se aproxima como ν/(1−ν) para deformación plana.\n"
                "- **`sigma_v0_eff_kpa` — esfuerzo vertical efectivo geostático:** incluye pesos unitarios y nivel freático a la profundidad de referencia; kPa.\n"
                "- **`p0_reference_kpa` — esfuerzo medio efectivo inicial:** p′₀=σ′v₀(1+2K₀)/3; kPa.\n"
                "- **`reference_depth_m` — profundidad de referencia:** punto representativo del perfil donde se evalúan los esfuerzos iniciales; m."
            )
        st.caption(
            "C, h, α y m no fueron medidos en P09: se proponen para este prototipo a partir de ensayos CID sintéticos o hipótesis explícitas. "
            "La guía sí aporta OCR, Cc, Cs, E, ν y pesos unitarios usados en las derivaciones. Para la formulación del material, consulte la "
            "[documentación de OpenSees para Bounding Cam Clay](https://opensees.berkeley.edu/wiki/index.php?title=Bounding_Cam_Clay)."
        )

    with st.expander("¿Qué criterios del taller se muestran?", expanded=False):
        st.markdown(
            f"P09 toma como referencia un asentamiento total de **{payload['criteria']['settlement_limit_mm']:.0f} mm** y una distorsión angular de **1/500**. "
            "El criterio de asentamiento se puede comparar con St OpenSees; la distorsión entre apoyos requiere interpretarse con cautela porque "
            "cada cimentación se analizó de forma individual y no se modeló la interacción del grupo."
        )

    with st.expander("Configuración reproducible de las corridas", expanded=False):
        info = {
            "Estado del lote": analysis.get("status"),
            "Df (m)": analysis.get("embedment_m"),
            "Drenaje": analysis.get("drainage"),
            "Tiempo de consolidación (años)": analysis.get("time_years"),
            "Tiempos guardados (años)": available_years,
            "Pasos de integración del primer horizonte": analysis.get("time_steps"),
            "Pasos particulares por zapata": analysis.get("time_steps_by_case", {}),
            "Altura máxima de elemento (m)": analysis.get("max_element_height_m"),
            "Dominio lateral": f"{analysis.get('domain_width_factor')} B",
            "Versión de modelo": analysis.get("model_revision"),
            "Generación UTC": analysis.get("generated_utc"),
        }
        st.json(info, expanded=False)

with tabs[4]:
    st.header("Análisis de resultados · preguntas orientadoras")
    st.markdown(
        "Las respuestas usan las 24 corridas convergidas de OpenSees y los datos del taller P09. "
        "La referencia clásica se muestra por separado: sirve para comparar, no se suma ni calibra automáticamente la respuesta u-p."
    )

    if valid_results.empty:
        st.warning("No hay corridas OpenSees convergidas para sustentar estas respuestas.")
    else:
        df_m = float(analysis.get("embedment_m", 1.3))
        gw_depth = float(analysis.get("groundwater_depth_m", 4.6))
        gw = float(payload["criteria"].get("water_unit_weight_kn_m3", 9.81))
        settlement_limit = float(payload["criteria"].get("settlement_limit_mm", 25.0))
        n_cases = len(valid_results)
        st_values = valid_results[ST_OP_COL].astype(float)
        pass_count = int((st_values <= settlement_limit).sum())
        q_classic_values = [float(case["footing"]["bearing"]["q_net_service_kpa"]) for case in cases]
        q_adm_values = [float(case["footing"]["bearing"]["q_net_allowable_kpa"]) for case in cases]
        max_utilization = max(q / qa for q, qa in zip(q_classic_values, q_adm_values)) if cases else float("nan")
        max_util_case = cases[max(range(len(cases)), key=lambda i: q_classic_values[i] / q_adm_values[i])]["column"]["id"] if cases else "—"
        total_footing_area = sum(float(case["footing"]["B_m"]) * float(case["footing"]["L_m"]) for case in cases)
        plan_area = float(payload["project"]["plan_x_m"]) * float(payload["project"]["plan_y_m"])
        occupancy = 100.0 * total_footing_area / plan_area if plan_area else float("nan")
        widths = [float(case["footing"]["B_m"]) for case in cases]
        nearest_pair = (float("inf"), "—", "—")
        for i, first in enumerate(cases):
            p1 = first["column"]["position"]
            x1, y1 = float(first["column"]["x_m"]), float(first["column"]["y_m"])
            for second in cases[i + 1:]:
                x2, y2 = float(second["column"]["x_m"]), float(second["column"]["y_m"])
                distance = ((x1 - x2) ** 2 + (y1 - y2) ** 2) ** 0.5
                if distance < nearest_pair[0]:
                    nearest_pair = (distance, first["column"]["id"], second["column"]["id"])

        with st.container(border=True):
            st.subheader("Cifras principales que sustentan las respuestas")
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Corridas OpenSees válidas", f"{n_cases} / {len(cases)}")
            m2.metric("Cumplen St ≤ 25 mm", f"{pass_count} / {n_cases}")
            m3.metric("Ocupación de planta", f"{occupancy:.1f}%")
            m4.metric("Mayor uso de q admisible", f"{max_utilization * 100:.1f}% · {max_util_case}")

        with st.expander("1. ¿Qué profundidad de desplante seleccionaría y por qué descartar E1?", expanded=True):
            st.markdown(
                f"**Adoptaría Df={df_m:.2f} m, apoyando la zapata en E2**, que se extiende de 1.30 a 6.90 m. "
                "E1 se descarta como apoyo por ser un relleno arcilloso de compacidad errática: su variación de colocación y humedad puede producir "
                "asentamientos diferenciales y hace incierta la representatividad de una propiedad puntual. Este argumento es de **calidad y continuidad del terreno**, "
                "no solo de resistencia. En la geometría adoptada, la excavación hasta Df=1.30 m retira E1; por eso la malla OpenSees y el cálculo clásico asignan "
                "espesor activo cero a E1. E2 es una arcilla CH expansiva, así que escogerla como plano de apoyo no elimina la necesidad de revisar deformaciones y cambios de humedad."
            )

        with st.expander("2. ¿Cómo afectan el nivel freático a q y a γ̄? ¿Cuánto disminuye la capacidad?", expanded=False):
            st.markdown(
                f"Por encima del nivel freático ({gw_depth:.2f} m) se integra el peso unitario natural; por debajo se usa el peso sumergido "
                f"γ′=γsat−γw. Así, el término de sobrecarga efectiva q′ no desaparece: crece con menor pendiente bajo el agua. "
                "Para cuantificarlo, se toma **solo como escenario ilustrativo** una base a Df=5.00 m en E2 y una zapata cuadrada B=1.20 m. "
                "Con el nivel freático a 4.60 m, q′=82.12 kPa y γ̄′ bajo la base=8.49 kN/m³; si el perfil estuviera seco, q′=85.52 kPa y γ̄=17.00 kN/m³. "
                "Con Terzaghi, φ′=21°, c′=22 kPa y FS=3, la capacidad neta admisible ilustrativa baja de **333.33 a 321.69 kPa**: "
                "una pérdida de **11.65 kPa (3.5%)**. La disminución porcentual es moderada aquí porque el término cohesivo aporta una parte importante de la capacidad. "
                f"Este no es el caso ejecutado: el proyecto usa Df={df_m:.2f} m y el nivel freático está a {gw_depth:.2f} m; el término q′ a la base no queda reducido por agua en esa condición."
            )

        with st.expander("3. ¿Gobierna la capacidad portante o el asentamiento? Demuéstrelo con números.", expanded=False):
            st.markdown(
                f"**En el conjunto actual gobierna el asentamiento de servicio:** {n_cases - pass_count} de {n_cases} zapatas superan el límite de "
                f"{settlement_limit:.0f} mm; el asentamiento total a {selected_time} varía entre **{st_values.min():.2f} y {st_values.max():.2f} mm** (media {st_values.mean():.2f} mm). "
                f"Solo {pass_count} caso(s) cumple(n) ese criterio. La revisión clásica independiente de capacidad también queda ajustada: la zapata {max_util_case} "
                f"usa el **{max_utilization * 100:.2f}%** de q neta admisible según Terzaghi. Por tanto, el problema que más casos incumple es el asentamiento, "
                "pero la capacidad tampoco debe darse por holgada. OpenSees aquí calcula respuesta de servicio; no representa una comprobación de capacidad última."
            )

        with st.expander("4. ¿Qué implica Cc=0.14 y OCR=2.0 en E1? ¿Por qué no basta el asentamiento elástico?", expanded=False):
            st.markdown(
                "OCR=2 indica que el esfuerzo de preconsolidación es aproximadamente el doble del esfuerzo vertical efectivo actual. Mientras el incremento de esfuerzo "
                "no supere ese umbral, E1 responde principalmente en recomprensión; al excederlo, puede entrar en compresión virgen, gobernada por Cc=0.14. "
                "El asentamiento elástico inmediato por sí solo omite la generación y disipación temporal de presión de poros, y por ello no describe el asentamiento "
                "por consolidación ni su evolución. **En este caso E1 se excava hasta su base y no aporta deformación bajo la zapata**; esos parámetros serían relevantes "
                "si parte del relleno permaneciera bajo la cimentación o si se evaluara otra profundidad de desplante. La arcilla E2 que sí queda bajo la base tiene Cc=0.36 y OCR=3.5."
            )

        with st.expander("5. ¿Por qué aumentar B no siempre resuelve el problema?", expanded=False):
            e2 = next((layer for layer in payload.get("strata", []) if layer.get("name") == "E2"), {})
            e3 = next((layer for layer in payload.get("strata", []) if layer.get("name") == "E3"), {})
            e2_below_base = max(0.0, float(e2.get("bottom_m", df_m)) - df_m)
            e3_below_base = max(0.0, float(e3.get("bottom_m", df_m)) - df_m)
            max_b = max(widths) if widths else 0.0
            st.markdown(
                f"Al aumentar B puede crecer el término geométrico de capacidad, pero también se ensancha el bulbo de esfuerzos y aumenta el volumen de suelo solicitado. "
                f"Como referencia de alcance —no como frontera exacta— una profundidad de influencia de 1.5–2B para el mayor ancho actual B={max_b:.2f} m sería del orden de "
                f"{1.5 * max_b:.1f}–{2.0 * max_b:.1f} m bajo la base. E2 tiene {e2_below_base:.1f} m bajo Df, de modo que ese intervalo llega prácticamente a su límite; "
                f"el campo de esfuerzos más profundo puede afectar también E3, que continúa {e3_below_base:.1f} m. Un ancho mayor puede aumentar el asentamiento total o alcanzar estratos compresibles más profundos. "
                "Por eso se debe revisar capacidad, asentamiento y separación entre zapatas en conjunto."
            )

        with st.expander("6. ¿Qué ancho vuelve inviable la solución aislada con separación mínima de 4.24 m?", expanded=False):
            dmin = nearest_pair[0]
            max_equal_width = dmin
            width_now_max = max(widths) if widths else 0.0
            st.markdown(
                f"La menor separación medida en la planta es **{dmin:.2f} m** entre {nearest_pair[1]} y {nearest_pair[2]} (la guía la redondea a 4.24 m). "
                f"Para dos zapatas de igual ancho, B={max_equal_width:.2f} m hace que sus bordes apenas se toquen; con **B>{max_equal_width:.2f} m** se superponen y dejan de ser aisladas. "
                f"Para anchos distintos, la condición geométrica es (B₁+B₂)/2 < s. El ancho máximo actual es {width_now_max:.2f} m, así que en ese par de zapatas iguales quedarían "
                f"{dmin - width_now_max:.2f} m libres entre bordes. La interacción del grupo puede volverse importante antes del contacto, y no está modelada porque cada zapata se analizó por separado."
            )

        with st.expander("7. ¿Desde qué ocupación de planta dejarían de convenir zapatas aisladas?", expanded=False):
            st.markdown(
                f"Adoptaría **50% como umbral práctico de alerta**, no como límite de una norma: a partir de esa ocupación disminuyen los espacios para excavación, formaleta, "
                "tolerancias e instalaciones, y aumentan las zonas de interacción entre bulbos. En ese rango compararía explícitamente zapatas combinadas y losa de cimentación "
                f"con análisis estructural y geotécnico del grupo. La ocupación calculada hoy es **{occupancy:.1f}%** ({total_footing_area:.1f} m² de zapatas en una planta de "
                f"{plan_area:.1f} m²), menor que el umbral; esta fracción por sí sola no demuestra que el diseño sea adecuado, pues hay que considerar separación y asentamiento diferencial."
            )

        with st.expander("8. ¿Qué diferencias hay entre el cálculo manual y OpenSees?", expanded=False):
            op_sc = valid_results[SC_OP_COL].dropna().astype(float)
            cl_sc = valid_results[SC_CLASSIC_COL].dropna().astype(float)
            mean_err = mean_relative_error.dropna().astype(float)
            signed_mm = float((op_sc.reset_index(drop=True) - cl_sc.reset_index(drop=True)).mean()) if len(op_sc) == len(cl_sc) and len(op_sc) else float("nan")
            st.markdown(
                f"**Método.** La referencia clásica representa la misma franja 2D; estima el inmediato con módulos confinados y la consolidación con Cc/Cs, e₀ y OCR, usando k y rigidez de la corrida para su difusión estratificada. Su total suma ambos componentes clásicos. OpenSees resuelve la respuesta transitoria acoplada u-p "
                "con elementos 9_4_QuadUP y BoundingCamClay en las arcillas (OCR incorporado al material); E4 y E5 se idealizan con ElasticIsotropic. "
                f"En las 24 corridas, la consolidación a {selected_time} promedia **{op_sc.mean():.2f} mm en OpenSees** y **{cl_sc.mean():.2f} mm en el cálculo clásico**; "
                f"la diferencia relativa absoluta media por zapata es **{mean_err.mean():.1f}%** y la diferencia media firmada OpenSees−clásico es {signed_mm:.2f} mm. "
                "Esta diferencia cuantifica discrepancia entre métodos, no error frente a una medición de campo; no se deben sumar los resultados ni ajustar uno para forzar coincidencia.\n\n"
                f"**Convención.** El conjunto usa γw={gw:.2f} kN/m³; si una hoja manual usa 10.00 kN/m³, la diferencia es {10.0 - gw:.2f} kN/m³ ({(10.0 / gw - 1.0) * 100:.2f}%). "
                "Esto modifica γ′ y los esfuerzos efectivos; la referencia clásica actual usa γw del proyecto al convertir k y el almacenamiento en difusividad.\n\n"
                "**Errores propios a revisar.** Sin una hoja de cálculo manual entregada no es posible atribuir ni cuantificar errores aritméticos concretos. "
                "Al cotejarla, verificar unidades (MPa/kPa y m/mm), uso de carga de servicio para asentamientos, profundidad y espesores activos, nivel freático, "
                "consistencia entre k, rigidez y almacenamiento, y formar el total de cada método con sus propios componentes. La diferencia entre formulaciones debe mantenerse separada de esos errores de transcripción o cálculo. "
                "En este proyecto se compara **cálculo manual clásico vs OpenSees u-p**; CimentApp no es el software usado."
            )
            st.dataframe(selected_comparison_summary.style.format({
                "Media OpenSees (mm)": "{:.3f}", "Media clásica (mm)": "{:.3f}",
                "Diferencia absoluta media (mm)": "{:.3f}", "Diferencia relativa media (%)": "{:.1f}%",
            }), hide_index=True, width="stretch", alt="Diferencias de los tres componentes entre cálculo clásico y OpenSees")

with tabs[5]:
    st.header("Desarrollo de las actividades del taller")
    st.markdown(
        "Cada actividad tiene su propia pestaña. Los resultados de OpenSees se identifican como tales; las ecuaciones clásicas se conservan como una ruta independiente. "
        "El conjunto guardado contiene una corrida u-p por zapata para Df=1,30 m, no una corrida OpenSees para cada profundidad o condición de resistencia."
    )

    activity_tabs = st.tabs([
        "1 · Desplante", "2 · Predimensionar", "3 · Capacidad", "4 · Asentamientos",
        "5 · Esfuerzos totales", "6 · Esfuerzos efectivos", "7 · Comparar condiciones",
        "8 · Dimensiones y tipología", "9 · Contrastar métodos", "10 · Diferencias",
        "11 · Conclusiones",
    ])

    df_base = float(analysis.get("embedment_m", 1.3))
    gw_level = float(analysis.get("groundwater_depth_m", 4.6))
    settlement_limit_mm = float(payload["criteria"].get("settlement_limit_mm", 25.0))
    valid_case_ids = set(valid_results["Zapata"].astype(str))
    converged_cases = [case for case in cases if case["column"]["id"] in valid_case_ids]
    most_loaded = max(converged_cases, key=lambda item: float(item["column"]["Pserv_kN"])) if converged_cases else None
    op_sc_values = valid_results[SC_OP_COL].dropna().astype(float)
    cl_sc_values = valid_results[SC_CLASSIC_COL].dropna().astype(float)
    relative_sc_values = valid_results["Diferencia relativa de consolidación (%)"].dropna().astype(float)

    with activity_tabs[0]:
        st.subheader("Actividad 1 · Selección de la profundidad de desplante")
        st.markdown(
            f"El nivel freático está a **{gw_level:.2f} m**. La tabla evalúa tres alternativas del perfil; solo Df={df_base:.2f} m es la configuración efectivamente corrida en el JSON. "
            "Las otras profundidades sirven para justificar una selección y requieren volver a dimensionar y ejecutar OpenSees antes de tratarlas como resultados."
        )
        depth_options = pd.DataFrame([
            {"Df (m)": 0.80, "Estrato bajo la base": "E1 · relleno CL", "Nivel freático": f"{gw_level - 0.80:.2f} m bajo la base", "Factibilidad": "Excavación somera; se apoya en relleno errático; se descarta"},
            {"Df (m)": 1.30, "Estrato bajo la base": "E2 · arcilla CH", "Nivel freático": f"{gw_level - 1.30:.2f} m bajo la base", "Factibilidad": "Excavación somera; retira E1 y deja la base sobre E2; caso analizado"},
            {"Df (m)": 5.00, "Estrato bajo la base": "E2 · arcilla CH", "Nivel freático": f"{5.00 - gw_level:.2f} m sobre la base", "Factibilidad": "Base bajo el agua; requiere evaluar abatimiento, estabilidad y costo de excavación"},
        ])
        st.dataframe(depth_options, hide_index=True, width="stretch", alt="Comparación preliminar de tres profundidades de desplante")
        st.info(
            "La guía sitúa el nivel freático dentro de E2. La selección de Df=1,30 m es el escenario de referencia del prototipo, no una optimización entre tres análisis: "
            "solo esa profundidad tiene dimensiones y resultados u-p guardados. Además, al excavar hasta la base de E1, su consolidación primaria no aparece bajo estas zapatas."
        )

    with activity_tabs[1]:
        st.subheader("Actividad 2 · Predimensionamiento de las zapatas")
        st.markdown(
            "La guía no entrega B y L. El conjunto guardado adopta zapatas cuadradas y busca el primer ancho, en saltos de 0,05 m y con mínimo asumido de 1,20 m, "
            "que satisface la capacidad admisible neta de Terzaghi con Pserv y FS=3. Esto define geometrías preliminares; no equivale a una dimensión final verificada por asentamiento."
        )
        preliminary = valid_results[[
            "Zapata", "Carga de servicio (kN)", "B (m)", "L (m)", "q neta (kPa)",
            "Criterio St ≤ 25 mm",
        ]].copy()
        preliminary = preliminary.rename(columns={
            "Carga de servicio (kN)": "Pserv (kN)",
            "B (m)": "B preliminar (m)", "L (m)": "L preliminar (m)",
            "q neta (kPa)": "q neta de servicio (kPa)",
        })
        st.dataframe(preliminary, hide_index=True, width="stretch", alt="Predimensionamiento clásico preliminar y asentamiento OpenSees por zapata")
        st.caption("Fuente de B y L: predimensionamiento clásico independiente. Las respuestas Si, Sc y St de la tabla provienen de OpenSees u-p.")

    with activity_tabs[2]:
        st.subheader("Actividad 3 · Verificación de capacidad portante")
        st.markdown(
            "El JSON conserva la verificación clásica de **Terzaghi** que generó las dimensiones. La presión neta de servicio descuenta el esfuerzo geostático excavado e incluye "
            "el peso propio de la zapata y el suelo de cobertura en la presión de contacto. OpenSees en este proyecto no calcula capacidad última; Meyerhof tampoco está calculado en el conjunto guardado."
        )
        capacity = []
        for case in converged_cases:
            bearing = case["footing"]["bearing"]
            capacity.append({
                "Zapata": case["column"]["id"],
                "Pserv (kN)": case["column"]["Pserv_kN"],
                "B=L (m)": case["footing"]["B_m"],
                "q contacto (kPa)": case["footing"]["q_contact_kPa"],
                "q neta servicio (kPa)": bearing["q_net_service_kpa"],
                "q neta admisible · Terzaghi (kPa)": bearing["q_net_allowable_kpa"],
                "FS": bearing["factor_safety"],
                "Uso de qadm (%)": 100 * bearing["q_net_service_kpa"] / bearing["q_net_allowable_kpa"],
            })
        capacity_df = pd.DataFrame(capacity)
        st.dataframe(capacity_df, hide_index=True, width="stretch", alt="Presiones actuantes y capacidad admisible neta de Terzaghi por zapata")
        st.warning(
            "Para completar literalmente la actividad faltan las capacidades de Meyerhof y el barrido Terzaghi/Meyerhof para tres Df. "
            "No se atribuye esa verificación a OpenSees ni se presenta el predimensionamiento Terzaghi como resultado de Meyerhof."
        )

    with activity_tabs[3]:
        st.subheader("Actividad 4 · Asentamientos y diferencia entre columnas")
        if most_loaded:
            op = opensees_at_time(most_loaded, selected_year)
            col1, col2, col3, col4 = st.columns(4)
            col1.metric("Columna más cargada", most_loaded["column"]["id"], f"Pserv={most_loaded['column']['Pserv_kN']:.0f} kN")
            col2.metric("Inmediato OpenSees", f"{op['Si_mm']:.2f} mm")
            col3.metric(f"Consolidación OpenSees · {selected_time}", f"{op['Sc_mm']:.2f} mm")
            col4.metric(f"Total OpenSees · {selected_time}", f"{op['St_mm']:.2f} mm")
            st.markdown(
                f"Para **{most_loaded['column']['id']}**, el total es Si+Sc={op['Si_mm']:.2f}+{op['Sc_mm']:.2f}="
                f"**{op['St_mm']:.2f} mm**. El historial de OpenSees u-p usa Df={df_base:.2f} m y no incorpora deformación de E1 bajo la base porque su espesor activo es cero."
            )
        st.markdown("**Mayores diferencias calculadas entre apoyos cercanos** (corridas independientes, sin interacción de grupo):")
        if not angular_results.empty:
            display_pairs = angular_results.drop(columns=["valor_ratio"], errors="ignore").head(5)
            st.dataframe(display_pairs, hide_index=True, width="stretch", alt="Pares de columnas cercanas con mayores diferencias de asentamiento OpenSees")
            st.caption("La comparación entre asentamientos individuales no modela interacción de zapatas; la distorsión debe tomarse como indicador preliminar.")
        st.info("El objetivo específico de la guía pide la consolidación de E1. Ese componente no puede reportarse para el caso adoptado: E1 se retira al excavar hasta Df=1,30 m.")

    with activity_tabs[4]:
        st.subheader("Actividad 5 · Análisis bajo esfuerzos totales")
        strata_total = pd.DataFrame(payload.get("strata", []))
        total_cols = [c for c in ["name", "uscs", "top_m", "bottom_m", "cu_kpa", "phi_undrained_deg"] if c in strata_total.columns]
        total_view = strata_total[total_cols].rename(columns={
            "name": "Estrato", "uscs": "USCS", "top_m": "Desde (m)", "bottom_m": "Hasta (m)",
            "cu_kpa": "cu (kPa)", "phi_undrained_deg": "φu (°)",
        })
        st.dataframe(total_view, hide_index=True, width="stretch", alt="Parámetros no drenados guardados por estrato")
        st.warning(
            "No hay en resultados_p09.json una corrida OpenSees independiente configurada con el análisis de resistencia total/no drenada solicitado. "
            "La corrida u-p actual es una formulación acoplada con BoundingCamClay calibrado sintéticamente en esfuerzos efectivos; sus resultados no se etiquetan como una corrida total-esfuerzo con cu."
        )
        st.markdown("Para completar esta actividad deben ejecutarse y guardarse casos con los valores cu de la tabla, incluyendo los apoyos y la etapa de carga adecuados; hasta entonces no se concluye capacidad total-esfuerzo.")

    with activity_tabs[5]:
        st.subheader("Actividad 6 · Análisis bajo esfuerzos efectivos")
        strata_effective = pd.DataFrame(payload.get("strata", []))
        effective_cols = [c for c in ["name", "uscs", "top_m", "bottom_m", "phi_effective_deg", "c_effective_kpa", "OCR", "gamma_kn_m3", "gamma_sat_kn_m3"] if c in strata_effective.columns]
        effective_view = strata_effective[effective_cols].rename(columns={
            "name": "Estrato", "uscs": "USCS", "top_m": "Desde (m)", "bottom_m": "Hasta (m)",
            "phi_effective_deg": "φ′ (°)", "c_effective_kpa": "c′ (kPa)", "OCR": "OCR",
            "gamma_kn_m3": "γ natural (kN/m³)", "gamma_sat_kn_m3": "γsat (kN/m³)",
        })
        st.dataframe(effective_view, hide_index=True, width="stretch", alt="Parámetros drenados y pesos unitarios del perfil")
        st.markdown(
            "La corrida OpenSees disponible es **u-p transitoria**: combina desplazamientos con presión de poros y usa BoundingCamClay en las arcillas, con OCR de P09 y "
            "parámetros faltantes calibrados mediante CID sintéticos. Este es el análisis OpenSees guardado; no debe confundirse con una fórmula de consolidación clásica. "
            "E4 y E5 usan ElasticIsotropic como aproximación lineal del prototipo."
        )

    with activity_tabs[6]:
        st.subheader("Actividad 7 · ¿Qué condición gobierna?")
        n_over = int((valid_results[ST_OP_COL].astype(float) > settlement_limit_mm).sum()) if not valid_results.empty else 0
        st.markdown(
            f"**Conclusión para los resultados que sí existen:** el asentamiento de servicio gobierna la aceptación del conjunto: {n_over} de {len(valid_results)} zapatas superan "
            f"{settlement_limit_mm:.0f} mm. El máximo es {valid_results[ST_OP_COL].max():.2f} mm. "
            "En capacidad, la zapata más exigida alcanza el límite de la verificación Terzaghi preliminar, por lo que tampoco se considera holgada."
        )
        st.error(
            "No es posible afirmar cuál condición de resistencia —total/no drenada o efectiva/drenada— resulta más desfavorable: el JSON contiene una corrida u-p efectiva y no contiene una corrida total-esfuerzo independiente. "
            "La comparación de resistencia debe esperar a que ambas rutas se calculen con el mismo Df, geometría, carga y convención de FS."
        )
        st.caption("La respuesta física esperada depende de la trayectoria y drenaje: corto plazo se contrasta con cu; largo plazo, con c′/φ′ y esfuerzos efectivos. No se infiere el resultado comparativo solo por mirar los valores de cu y φ′.")

    with activity_tabs[7]:
        st.subheader("Actividad 8 · Dimensiones, traslapos y tipología")
        dimension_view = valid_results[["Zapata", "B (m)", "L (m)", "Carga de servicio (kN)", ST_OP_COL]].rename(columns={
            "B (m)": "B preliminar (m)", "L (m)": "L preliminar (m)", "Carga de servicio (kN)": "Pserv (kN)",
        })
        st.dataframe(dimension_view, hide_index=True, width="stretch", alt="Dimensiones preliminares, carga y asentamiento total por cimentación")
        overlap_rows = []
        for idx, first in enumerate(converged_cases):
            for second in converged_cases[idx + 1:]:
                c1, c2 = first["column"], second["column"]
                spacing = ((float(c1["x_m"]) - float(c2["x_m"])) ** 2 + (float(c1["y_m"]) - float(c2["y_m"])) ** 2) ** 0.5
                clear = spacing - (float(first["footing"]["B_m"]) + float(second["footing"]["B_m"])) / 2.0
                overlap_rows.append({"Par": f"{c1['id']}–{c2['id']}", "Separación (m)": spacing, "Luz libre (m)": clear, "Estado": "Traslapa" if clear <= 0 else "Sin traslapo"})
        overlap_view = pd.DataFrame(overlap_rows).sort_values("Luz libre (m)") if overlap_rows else pd.DataFrame()
        n_overlap = int((overlap_view["Estado"] == "Traslapa").sum()) if not overlap_view.empty else 0
        st.markdown(
            f"El ancho máximo actual es {max(widths):.2f} m y la separación mínima entre centros es {nearest_pair[0]:.2f} m. "
            f"La ocupación conjunta preliminar es **{occupancy:.1f}%** ({total_footing_area:.1f} de {plan_area:.1f} m²). "
            f"La revisión geométrica encuentra **{n_overlap} traslapos**; esto no demuestra cumplimiento geotécnico, porque {len(valid_results) - int((valid_results['Criterio St ≤ 25 mm'] == 'Cumple').sum())} zapatas superan el criterio de asentamiento."
        )
        st.dataframe(overlap_view.head(8) if not overlap_view.empty else overlap_view, hide_index=True, width="stretch", alt="Pares de zapatas con menor separación libre")
        st.markdown("#### Proceso de decisión de la tipología")
        with st.expander("1 · Zapatas aisladas", expanded=True):
            st.markdown(f"No se aceptan todavía: geométricamente no hay traslapos, pero {n_over} de {len(valid_results)} superan el asentamiento de referencia. Se necesita revisar una alternativa o modificar el diseño y volver a correr OpenSees.")
        with st.expander("2 · Zapatas combinadas o vigas de cimentación", expanded=False):
            st.markdown("Procede evaluarlas por asentamientos diferenciales y compatibilidad estructural aunque los cimientos no se traslapen. El cálculo actual analiza cada zapata aislada y no incluye interacción de grupo; por tanto, esta alternativa no está verificada todavía.")
        with st.expander("3 · Losa de cimentación", expanded=False):
            st.markdown(f"La guía sugiere considerar la losa cuando la ocupación supera aproximadamente 50%. El conjunto tiene {occupancy:.1f}%, así que ese umbral de área no activa por sí solo la losa; los asentamientos siguen siendo un problema independiente.")
        with st.expander("4 · Cimentación profunda", expanded=False):
            st.markdown("No se justifica aún: faltan comparación de costos, constructibilidad de excavación/abatimiento y evaluación cuantitativa de alternativas superficiales. La guía pide demostrar por qué estas no proceden antes de pasar a pilotes.")
        st.caption(f"Las dimensiones B y L son preliminares por capacidad; a {selected_time}, {n_over} de {len(valid_results)} corridas exceden el criterio de asentamiento.")

    with activity_tabs[8]:
        st.subheader("Actividad 9 · Contraste entre cálculo manual y OpenSees")
        st.markdown(f"Se contrastan **asentamiento inmediato, asentamiento por consolidación y asentamiento total a {selected_time}**, cada uno con la misma magnitud del otro método. La diferencia porcentual usa como denominador el resultado clásico de ese componente.")
        st.dataframe(selected_comparison_summary.style.format({
            "Media OpenSees (mm)": "{:.3f}", "Media clásica (mm)": "{:.3f}",
            "Diferencia absoluta media (mm)": "{:.3f}", "Diferencia relativa media (%)": "{:.1f}%",
        }), hide_index=True, width="stretch", alt="Resumen independiente de las tres comparaciones")
        st.dataframe(selected_comparison.drop(columns=["Tiempo (años)"]).style.format({
            "OpenSees (mm)": "{:.3f}", "Clásico (mm)": "{:.3f}",
            "Diferencia firmada (mm)": "{:+.3f}", "Diferencia absoluta (mm)": "{:.3f}",
            "Diferencia relativa (%)": "{:.1f}%",
        }, na_rep="—"), hide_index=True, width="stretch", alt="Inmediato, consolidación y total de todas las zapatas, con sus diferencias en milímetros y porcentaje")
        st.caption("La referencia clásica comparte la franja 2D, la carga, la estratigrafía, k y las condiciones de drenaje de OpenSees. Para la deformación usa su ley Cc/Cs, e₀ y OCR, y para la velocidad usa difusión linealizada con la rigidez de los materiales OpenSees. Cada total suma los componentes de su propio método. Los gráficos por componente están en Comparación.")

    with activity_tabs[9]:
        st.subheader("Actividad 10 · Clasificación de las diferencias")
        gw_value = float(payload["criteria"].get("water_unit_weight_kn_m3", 9.81))
        st.markdown(
            f"**Diferencia de método:** OpenSees resuelve desplazamientos y presión de poros con una malla 2D u-p y BCC; la referencia representa la misma franja y condiciones hidráulicas con elasticidad confinada y difusión 1D por estratos, manteniendo Cc/Cs y OCR para la compresión. La difusividad clásica se deriva de k y la rigidez confinada de los materiales OpenSees. Cada ruta suma sus propios componentes para el total. "
            f"En consolidación a {selected_time}, la discrepancia relativa absoluta media es {relative_sc_values.mean():.1f}%. No es un error experimental: no hay mediciones de campo con las cuales calcular error.\n\n"
            f"**Diferencia de convención:** el valor del proyecto es γw={gw_value:.2f} kN/m³; usar 10.00 cambia γw en {10.0 - gw_value:.2f} kN/m³, aproximadamente {(10.0 / gw_value - 1.0) * 100:.2f}%. La referencia clásica usa γw del proyecto al convertir k y almacenamiento en difusividad.\n\n"
            "**Error propio:** no se puede asignar sin una hoja de cálculo manual independiente. Al comparar, revisar carga de servicio, conversiones MPa↔kPa y m↔mm, espesores activos (E1 se excava en el caso actual), nivel freático y consistencia entre k, rigidez y almacenamiento. La diferencia entre métodos debe separarse de errores de entrada, transcripción o aritmética."
        )

    with activity_tabs[10]:
        st.subheader("Actividad 11 · Conclusiones técnicas por objetivo específico")
        max_total = float(valid_results[ST_OP_COL].max()) if not valid_results.empty else float("nan")
        max_total_case = str(valid_results.loc[valid_results[ST_OP_COL].idxmax(), "Zapata"]) if not valid_results.empty else "—"
        conclusions = [
            ("1. Perfil y estrato de apoyo", f"Se adoptó E2 a Df={df_base:.2f} m como escenario de referencia. E1 es relleno de compacidad errática y se retira con la excavación; E5 es competente pero comienza a 16.40 m. La selección entre tres desplantes no quedó optimizada con corridas separadas."),
            ("2. Terzaghi y Meyerhof", "La geometría guardada se predimensionó con Terzaghi a un solo Df. Meyerhof y la comparación de capacidad para tres desplantes siguen pendientes; no se atribuyen a OpenSees."),
            ("3. Asentamiento de la columna más cargada", f"La columna {most_loaded['column']['id'] if most_loaded else '—'} (Pserv={most_loaded['column']['Pserv_kN'] if most_loaded else 0:.0f} kN) alcanza Si={opensees_at_time(most_loaded, selected_year)['Si_mm'] if most_loaded else float('nan'):.2f} mm, consolidación a {selected_time}={opensees_at_time(most_loaded, selected_year)['Sc_mm'] if most_loaded else float('nan'):.2f} mm y St={max_total:.2f} mm. Este St máximo corresponde a {max_total_case}. E1 no aporta Sc porque quedó excavado; se debe explicar esa diferencia frente al objetivo original."),
            ("4. Esfuerzos totales y efectivos", "Solo está guardada la respuesta u-p con BoundingCamClay calibrado hacia la resistencia efectiva y parámetros sintéticos. No se guardó una corrida total-esfuerzo independiente con cu; no se declara cuál condición de resistencia gobierna hasta ejecutar ambas."),
            ("5. Viabilidad geométrica y asentamientos", f"Las zapatas preliminares ocupan {occupancy:.1f}% de la planta y no presentan traslapos geométricos. Sin embargo, {n_over} de {len(valid_results)} superan 25 mm; la alternativa aislada no queda aceptada por asentamientos."),
            ("6. Tipología y contraste", f"La comparación incluye inmediato, consolidación y total con diferencias calculadas por separado; en consolidación la diferencia relativa media es {relative_sc_values.mean():.1f}%. Se deben estudiar combinadas/vigas por deformación diferencial; una losa no se activa solo por ocupación (umbral orientador 50%) y pilotes no se justifican sin comparar alternativas y costos."),
        ]
        for title, conclusion in conclusions:
            with st.expander(title, expanded=True):
                st.markdown(conclusion)
        st.warning("Estas conclusiones documentan el alcance de los resultados actuales. Las actividades marcadas como pendientes requieren cálculos/corridas adicionales antes de concluir un diseño definitivo.")

with tabs[6]:
    st.subheader("Asentamientos a 1, 5, 10 y 20 años")
    st.markdown(
        f"Cada zapata conserva una **misma historia OpenSees u-p hasta {time_label(float(analysis.get('time_years', 1)))}**, con la misma geometría, "
        "materiales, drenaje y carga de servicio constante. Los valores por año se guardan en pasos exactos del solver. "
        "El tiempo comienza al terminar la rampa de carga; un año equivale a 365,25 días."
    )
    if len(available_years) < 2:
        st.info("Este archivo todavía contiene solo un año. Las salidas a 1, 5, 10 y 20 años se mostrarán cuando se actualice el JSON con el análisis prolongado.")
    elif not time_results.empty:
        with st.container(horizontal=True):
            for years, group in time_results.groupby("Tiempo (años)", sort=True):
                st.metric(
                    f"Total máximo OpenSees · {time_label(years)}",
                    f"{group['Total OpenSees (mm)'].max():.3f} mm", border=True,
                )
        time_summary = component_results.groupby(["Tiempo (años)", "Componente"], sort=False).agg(**{
            "Zapatas": ("Zapata", "count"),
            "Media OpenSees (mm)": ("OpenSees (mm)", "mean"),
            "Media clásica (mm)": ("Clásico (mm)", "mean"),
            "Diferencia absoluta media (mm)": ("Diferencia absoluta (mm)", "mean"),
            "Diferencia relativa media (%)": ("Diferencia relativa (%)", "mean"),
        }).reset_index()
        st.dataframe(
            time_summary.style.format({
                "Tiempo (años)": "{:.0f}", "Media OpenSees (mm)": "{:.3f}",
                "Media clásica (mm)": "{:.3f}", "Diferencia absoluta media (mm)": "{:.3f}",
                "Diferencia relativa media (%)": "{:.1f}%",
            }), hide_index=True, width="stretch",
            alt="Resumen de inmediato, consolidación y total, con sus diferencias independientes, en los cuatro años de análisis",
        )
        means = time_summary.melt(
            id_vars=["Tiempo (años)", "Componente"],
            value_vars=["Media OpenSees (mm)", "Media clásica (mm)"],
            var_name="Método", value_name="Asentamiento medio (mm)",
        )
        means["Método"] = means["Método"].map({
            "Media OpenSees (mm)": "OpenSees u-p", "Media clásica (mm)": "Clásico independiente",
        })
        with st.container(border=True):
            st.subheader("Comparación de los tres asentamientos medios en los cuatro tiempos")
            for column, (label, _) in zip(st.columns(3), SETTLEMENT_COMPONENTS.values()):
                with column:
                    st.markdown(f"**{label}**")
                    means_chart = alt.Chart(means[means["Componente"] == label]).mark_bar().encode(
                        x=alt.X("Tiempo (años):O", sort=available_years, title="Tiempo (años)", axis=alt.Axis(labelAngle=0)),
                        y=alt.Y("Asentamiento medio (mm):Q"), xOffset="Método:N",
                        color=alt.Color("Método:N", scale=alt.Scale(
                            domain=["OpenSees u-p", "Clásico independiente"], range=["#168e86", "#dc861c"],
                        ), legend=alt.Legend(orient="top", columns=1)),
                        tooltip=["Método:N", "Tiempo (años):Q", alt.Tooltip("Asentamiento medio (mm):Q", format=".3f")],
                    ).properties(height=280)
                    st.altair_chart(means_chart, width="stretch", alt=f"{label} medio de todas las zapatas por ambos métodos a 1, 5, 10 y 20 años")

        names = [case["column"]["id"] for case in successful]
        selected_case_id = st.selectbox(
            "Consultar la historia de una zapata", names,
            index=names.index("C4") if "C4" in names else 0, key="time_case_id",
        )
        selected_case = next(case for case in successful if case["column"]["id"] == selected_case_id)
        case_times = time_results[time_results["Zapata"] == selected_case_id].copy()
        curve_component = st.segmented_control(
            "Asentamiento que se muestra en la historia",
            options=[label for label, _ in SETTLEMENT_COMPONENTS.values()],
            default="Asentamiento total", required=True, key="time_settlement_component",
        )
        component_key = next(key for label, key in SETTLEMENT_COMPONENTS.values() if label == curve_component)
        native_key = component_key.replace("_mm", "_UP_mm")
        classic_key = component_key.replace("_mm", "_classic_mm")
        curve_rows = [
            {"Tiempo (años)": point["time_years"], "Asentamiento (mm)": point[native_key], "Método": "OpenSees u-p"}
            for point in selected_case["opensees"]["history"]
        ] + [
            {"Tiempo (años)": point["time_years"], "Asentamiento (mm)": point[classic_key], "Método": "Clásico independiente"}
            for point in selected_case.get("classic_settlement_history", [])
        ]
        curves = pd.DataFrame(curve_rows)
        case_comparison = component_results[component_results["Zapata"] == selected_case_id].copy()
        endpoints = case_comparison[case_comparison["Componente"] == curve_component].melt(
            id_vars="Tiempo (años)", value_vars=["OpenSees (mm)", "Clásico (mm)"],
            var_name="Método", value_name="Asentamiento (mm)",
        )
        endpoints["Método"] = endpoints["Método"].map({
            "OpenSees (mm)": "OpenSees u-p", "Clásico (mm)": "Clásico independiente",
        })
        method_color = alt.Color("Método:N", scale=alt.Scale(
            domain=["OpenSees u-p", "Clásico independiente"], range=["#168e86", "#dc861c"],
        ), legend=alt.Legend(orient="top", direction="horizontal"))
        with st.container(border=True):
            st.subheader(f"{curve_component} en el tiempo · {selected_case_id}")
            curve = alt.Chart(curves).mark_line(strokeWidth=2.5).encode(
                x=alt.X("Tiempo (años):Q", scale=alt.Scale(domain=[0, float(analysis["time_years"])]),
                        axis=alt.Axis(values=[0, *available_years], labelAngle=0)),
                y=alt.Y("Asentamiento (mm):Q", title=f"{curve_component} (mm)", scale=alt.Scale(domainMin=0)),
                color=method_color, order="Tiempo (años):Q",
                strokeDash=alt.condition(alt.datum["Método"] == "Clásico independiente", alt.value([6, 4]), alt.value([1, 0])),
                tooltip=["Método:N", alt.Tooltip("Tiempo (años):Q", format=".3g"), alt.Tooltip("Asentamiento (mm):Q", format=".3f")],
            )
            markers = alt.Chart(endpoints).mark_circle(size=70).encode(
                x="Tiempo (años):Q", y="Asentamiento (mm):Q", color=method_color,
                tooltip=["Método:N", "Tiempo (años):Q", alt.Tooltip("Asentamiento (mm):Q", format=".3f")],
            )
            st.altair_chart((curve + markers).properties(height=360), alt=f"{curve_component} de {selected_case_id} por ambos métodos en los cuatro años solicitados")
            st.caption("Los puntos destacan las salidas de 1, 5, 10 y 20 años. OpenSees conserva su historia u-p. La referencia clásica mantiene constante el inmediato bajo carga fija, calcula su propia consolidación en tiempos intermedios y suma ambos para su total.")
        st.dataframe(case_comparison.drop(columns=["Zapata"]).style.format({
            "Tiempo (años)": "{:.0f}", "OpenSees (mm)": "{:.3f}", "Clásico (mm)": "{:.3f}",
            "Diferencia firmada (mm)": "{:+.3f}", "Diferencia absoluta (mm)": "{:.3f}",
            "Diferencia relativa (%)": "{:.1f}%",
        }, na_rep="—"), hide_index=True, width="stretch",
            alt=f"Inmediato, consolidación y total de {selected_case_id}, comparados por separado en los cuatro horizontes",
        )
        with st.expander("¿Por qué puede cambiar muy poco el asentamiento OpenSees después del primer año?"):
            first = case_times.iloc[0]
            last = case_times.iloc[-1]
            increment = float(last["Consolidación OpenSees (mm)"] - first["Consolidación OpenSees (mm)"])
            st.markdown(
                f"En {selected_case_id}, el incremento por consolidación entre {time_label(float(first['Tiempo (años)']))} "
                f"y {time_label(float(last['Tiempo (años)']))} es **{increment:.4f} mm**. Con una carga constante, "
                "la consolidación primaria tiende a estabilizarse al disiparse la presión de poros excedente; "
                f"a 1 año su máximo absoluto es {float(first['Presión de poros excedente máxima (kPa)']):.3e} kPa "
                f"y a 20 años es {float(last['Presión de poros excedente máxima (kPa)']):.3e} kPa. La referencia clásica tiene su propia "
                "tasa derivada de k y de la rigidez confinada, y su propia deformación final. Este modelo representa consolidación primaria; "
                "para estudiar deformación secundaria o fluencia durante décadas se requiere incorporarla al material."
            )
        with st.expander("¿Cómo se calcula la evolución de la referencia clásica alineada?"):
            st.markdown(
                "La referencia usa la permeabilidad vertical de las mismas capas y el módulo confinado linealizado "
                "de cada material de OpenSees para calcular una difusividad equivalente. Resuelve el flujo vertical "
                "por capas desde presión excedente cero en el nivel freático; en drenaje simple la base es impermeable "
                "y en drenaje doble también se drena la base. La compresión se calcula aparte con Cc/Cs, e₀ y OCR."
            )
            st.latex(r"c_{v,eq}=\frac{k}{\gamma_w m_v}=\frac{kM}{\gamma_w},\qquad M_{BCC}=K+\frac{4G}{3}")
            st.markdown(
                "La expresión usa unidades coherentes (k en m/s; M y γw en kPa y kN/m³, respectivamente) y convierte el tiempo a años para reportarlo. "
                "Es una aproximación 1D lineal para la difusión con las propiedades de la corrida; la compresión clásica Cc/Cs y la respuesta BCC no son la misma ley constitutiva."
            )
        st.subheader("Asentamiento total por ambos métodos en los cuatro tiempos")
        totals = time_results.pivot(index="Zapata", columns="Tiempo (años)", values=["Total OpenSees (mm)", "Total clásico (mm)"]).reindex(names)
        totals.columns = [f"{method} · {time_label(float(years))}" for method, years in totals.columns]
        st.dataframe(totals.style.format("{:.3f}"), width="stretch", alt="Asentamientos totales OpenSees y clásicos de las 24 zapatas a 1, 5, 10 y 20 años")
        st.download_button(
            "Descargar comparación de todos los tiempos (CSV)",
            component_results.to_csv(index=False).encode("utf-8-sig"),
            file_name="P09_asentamientos_1_5_10_20_anos.csv", mime="text/csv",
        )
    else:
        st.info("No hay resultados guardados para estos tiempos. Ejecute el generador de resultados del taller.")

st.divider()
st.caption(
    "P09 · los asentamientos usan carga de servicio · OpenSees y la referencia clásica se mantienen independientes · "
    "los datos sintéticos se identifican como supuestos"
)
