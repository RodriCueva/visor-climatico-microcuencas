
from pathlib import Path
import hashlib
import html
import sqlite3

import altair as alt
import folium
import geopandas as gpd
import pandas as pd
import streamlit as st
from folium.plugins import Fullscreen
from shapely.geometry import Point
from streamlit_folium import st_folium

st.set_page_config(
    page_title="Visor climático por microcuenca",
    page_icon="🌦️",
    layout="wide",
    initial_sidebar_state="expanded"
)

BASE = Path(__file__).resolve().parent
DATOS = BASE / "datos"
MICRO = DATOS / "MICROCUENCAS_VISOR.gpkg"
CLIMA = DATOS / "CLIMA_MICROCUENCAS.gpkg"
BD = DATOS / "BD_CLIMA_MICROCUENCAS.sqlite"

UH = {
    1: "Huaura", 2: "Mantaro", 3: "Huaral",
    4: "Chillón", 5: "Rímac", 6: "Lurín",
    7: "Mala", 8: "Cañete", 9: "Alto Huallaga",
    10: "Perené", 11: "Pachitea"
}

PALETA = [
    "#4878A8", "#C49A50", "#69A88D", "#A778B5",
    "#D47C60", "#6B9FA6", "#B7A45B", "#8E83B6",
    "#75A56D", "#C27C9E", "#D39B66", "#6689B5"
]

def color_clima(codigo, tipo="CLIMA"):
    texto = str(codigo).strip()
    if texto == "Glaciar":
        return "#D5EDF5"
    if texto == "Loma":
        return "#65A66A"
    if texto == "Lago Junin":
        return "#348DCE"
    if tipo == "SIN_CLASIFICACION":
        return "#D9DEE3"
    indice = int(
        hashlib.md5(texto.encode("utf-8")).hexdigest()[:8], 16
    ) % len(PALETA)
    return PALETA[indice]

def numero(valor, dec=2):
    try:
        return f"{float(valor):,.{dec}f}" if pd.notna(valor) else "—"
    except (ValueError, TypeError):
        return "—"

@st.cache_data(show_spinner="Cargando microcuencas...")
def leer_micro(path, mtime):
    g = gpd.read_file(path, layer="MICROCUENCAS_VISOR")
    g["ID_MICRO"] = g["ID_MICRO"].astype(int)
    g["ID_UH"] = g["ID_UH"].astype(int)
    return g

@st.cache_data(show_spinner=False)
def mapa_general(path, mtime, id_uh):
    g = leer_micro(path, mtime)
    g = g.loc[
        g["ID_UH"] == id_uh, ["ID_MICRO", "geometry"]
    ].copy()
    # Simplificación exclusivamente visual, en metros.
    g.geometry = g.geometry.simplify(
        35, preserve_topology=True
    )
    return g.to_crs(4326)

@st.cache_data(show_spinner="Leyendo polígonos climáticos...")
def leer_clima_micro(path, mtime, mid):
    g = gpd.read_file(
        path,
        layer="CLIMA_MICROCUENCAS",
        where=f"ID_MICRO = {int(mid)}",
        engine="pyogrio"
    )
    return g

@st.cache_data(show_spinner=False)
def leer_distribucion(path, mtime, mid):
    with sqlite3.connect(path) as con:
        return pd.read_sql_query(
            """
            SELECT CODIGO, DESCRIPCIO, TIPO_REG,
                   AREA_KM2, PORC_MICRO
            FROM TB_RESUMEN_CLIMA
            WHERE ID_MICRO = ?
            ORDER BY AREA_KM2 DESC
            """,
            con,
            params=(int(mid),)
        )

@st.cache_data(show_spinner=False)

@st.cache_data(show_spinner=False)
def leer_pp_mensual(path, mtime, mid):
    """Consulta los 12 promedios climatológicos de una microcuenca."""
    with sqlite3.connect(path) as conn:
        df = pd.read_sql_query(
            """
            SELECT *
            FROM TB_PISCO_PRECIPITACION_MENSUAL
            WHERE ID_MICRO = ?
            """,
            conn,
            params=(int(mid),)
        )
    return df

def leer_control(path, mtime, mid):
    with sqlite3.connect(path) as con:
        return pd.read_sql_query(
            """
            SELECT *
            FROM TB_CONTROL_CLIMA
            WHERE ID_MICRO = ?
            """,
            con,
            params=(int(mid),)
        )

TILES = {
    "Relieve topográfico (Esri)": (
        "https://server.arcgisonline.com/ArcGIS/rest/"
        "services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
        "Tiles © Esri"
    ),
    "CartoDB claro": ("CartoDB positron", "CartoDB"),
    "OpenStreetMap": ("OpenStreetMap", "OpenStreetMap"),
    "Sin mapa base": (None, None)
}

def crear_mapa(base):
    tile, atrib = TILES[base]
    mapa = folium.Map(
        location=[-11.3, -76.5],
        zoom_start=8,
        tiles=tile,
        attr=atrib,
        control_scale=True,
        prefer_canvas=True
    )
    Fullscreen(position="topright").add_to(mapa)
    return mapa

st.markdown("""
<style>
.block-container{
    padding-top:1.25rem;
    padding-bottom:2rem;
    max-width:1550px
}
[data-testid="stMetric"]{
    border:1px solid rgba(140,150,150,.22);
    border-radius:12px;
    padding:12px 15px
}
.legend-row{
    display:flex;
    align-items:center;
    gap:8px;
    margin:5px 0;
    font-size:.87rem
}
.legend-swatch{
    width:13px;
    height:13px;
    flex:none;
    border:1px solid #777;
    border-radius:2px
}
</style>
""", unsafe_allow_html=True)

st.title("Visor climático por microcuenca")
st.caption(
    "Clasificación SENAMHI · Variables PISCO · "
    "11 unidades hidrográficas · EPSG:32718"
)

for ruta in (MICRO, CLIMA, BD):
    if not ruta.is_file():
        st.error(f"No se encontró: {ruta}")
        st.stop()

try:
    micros = leer_micro(str(MICRO), MICRO.stat().st_mtime)
except Exception as exc:
    st.exception(exc)
    st.stop()

if "uh_actual" not in st.session_state:
    st.session_state.uh_actual = "Huaura"
if "id_actual" not in st.session_state:
    st.session_state.id_actual = None
if "vista_detalle" not in st.session_state:
    st.session_state.vista_detalle = False

with st.sidebar:
    st.header("Consulta")
    uh = st.selectbox(
        "Unidad hidrográfica",
        list(UH.values()),
        key="uh_actual"
    )
    id_uh = next(k for k, v in UH.items() if v == uh)
    subset = micros[micros["ID_UH"] == id_uh]
    ids = sorted(subset["ID_MICRO"].tolist())
    st.caption(f"{len(ids):,} microcuencas disponibles")

    buscar = st.text_input(
        "Buscar ID_MICRO",
        placeholder="Ej. 100001"
    )

    if st.button("Buscar microcuenca", use_container_width=True):
        try:
            mid = int(buscar.strip())
            if mid in ids:
                st.session_state.id_actual = mid
                st.session_state.vista_detalle = True
                st.rerun()
            else:
                st.warning("El ID no pertenece a esta unidad.")
        except ValueError:
            st.warning("Introduce un ID numérico.")

    if st.button(
        "Mostrar todas las microcuencas",
        use_container_width=True
    ):
        st.session_state.id_actual = None
        st.session_state.vista_detalle = False
        st.rerun()

    st.divider()
    st.subheader("Cartografía")
    base = st.selectbox(
        "Mapa base",
        list(TILES),
        index=0
    )
    st.caption(
        "Los mapas base requieren internet. "
        "Los datos temáticos se leen localmente."
    )

if st.session_state.id_actual not in ids:
    st.session_state.id_actual = None
    st.session_state.vista_detalle = False

if not st.session_state.vista_detalle:
    st.subheader(f"Microcuencas de {uh}")
    st.caption(
        "Haz clic dentro de una microcuenca "
        "para consultar su caracterización climática."
    )

    general = mapa_general(
        str(MICRO), MICRO.stat().st_mtime, id_uh
    )
    mapa = crear_mapa(base)

    folium.GeoJson(
        general.to_json(),
        name="Microcuencas",
        style_function=lambda f: {
            "fillColor": "#6ea9a0",
            "fillOpacity": 0.25,
            "color": "#4d817c",
            "weight": 0.65
        },
        highlight_function=lambda f: {
            "fillColor": "#e6b85c",
            "fillOpacity": 0.60,
            "color": "#b67522",
            "weight": 2
        },
        tooltip=folium.GeoJsonTooltip(
            fields=["ID_MICRO"],
            aliases=["ID_MICRO:"]
        )
    ).add_to(mapa)

    minx, miny, maxx, maxy = general.total_bounds
    mapa.fit_bounds([[miny, minx], [maxy, maxx]])

    evento = st_folium(
        mapa,
        height=660,
        use_container_width=True,
        key=f"general_{uh}_{base}",
        returned_objects=["last_object_clicked"]
    )

    click = (
        evento.get("last_object_clicked")
        if evento else None
    )

    if click and "lat" in click and "lng" in click:
        punto = gpd.GeoSeries(
            [Point(click["lng"], click["lat"])],
            crs=4326
        ).to_crs(micros.crs).iloc[0]

        posibles = subset[
            subset.geometry.intersects(punto)
        ]
        if not posibles.empty:
            st.session_state.id_actual = int(
                posibles.iloc[0]["ID_MICRO"]
            )
            st.session_state.vista_detalle = True
            st.rerun()

    st.caption(
        "Límites simplificados solo para visualización. "
        "Las áreas originales no se modifican."
    )

else:
    mid = int(st.session_state.id_actual)
    registro = subset.loc[
        subset["ID_MICRO"] == mid
    ].iloc[0]

    st.subheader(f"Microcuenca {mid} · {uh}")

    distribucion = leer_distribucion(
        str(BD), BD.stat().st_mtime, mid
    )
    clima = leer_clima_micro(
        str(CLIMA), CLIMA.stat().st_mtime, mid
    )

    c1, c2, c3 = st.columns(3)
    c1.metric(
        "Área de microcuenca",
        f"{numero(registro['AREA_MICRO_KM2'], 3)} km²"
    )
    c2.metric(
        "Categorías cartografiadas",
        f"{len(distribucion):,}"
    )
    c3.metric(
        "Superficie clasificada",
        f"{numero(registro['PORC_CLASIFICADO'])} %"
    )

    mapa_col, datos_col = st.columns(
        [1.20, 1.15],
        gap="medium"
    )

    with mapa_col:
        st.markdown("#### Mapa temático de clima")
        mapa = crear_mapa(base)

        if not clima.empty:
            clima_web = clima.to_crs(4326)

            for _, r in clima_web.iterrows():
                codigo = str(r["CODIGO"])
                tipo = str(r["TIPO_REG"])
                color = color_clima(codigo, tipo)

                texto = (
                    f"<b>Código:</b> {html.escape(codigo)}"
                    f"<br><b>Descripción:</b> "
                    f"{html.escape(str(r['DESCRIPCIO']))}"
                    f"<br><b>Tipo:</b> {html.escape(tipo)}"
                    f"<br><b>Área:</b> "
                    f"{numero(r['AREA_KM2'], 4)} km²"
                    f"<br><b>Porcentaje:</b> "
                    f"{numero(r['PORC_MICRO'])} %"
                )

                folium.GeoJson(
                    r.geometry.__geo_interface__,
                    style_function=lambda f, c=color: {
                        "fillColor": c,
                        "fillOpacity": 0.80,
                        "color": "#4a5358",
                        "weight": 0.7
                    },
                    highlight_function=lambda f: {
                        "weight": 2.2,
                        "color": "#172c43",
                        "fillOpacity": 0.95
                    },
                    tooltip=folium.Tooltip(
                        texto, sticky=True
                    ),
                    popup=folium.Popup(
                        texto, max_width=420
                    )
                ).add_to(mapa)

        limite = gpd.GeoSeries(
            [registro.geometry],
            crs=micros.crs
        ).to_crs(4326)

        folium.GeoJson(
            limite.iloc[0].__geo_interface__,
            style_function=lambda f: {
                "fillOpacity": 0,
                "color": "#202f39",
                "weight": 3
            },
            interactive=False
        ).add_to(mapa)

        minx, miny, maxx, maxy = limite.total_bounds
        dx = max(maxx-minx, 0.002)
        dy = max(maxy-miny, 0.002)

        mapa.fit_bounds([
            [miny-dy*.14, minx-dx*.14],
            [maxy+dy*.14, maxx+dx*.14]
        ])

        st_folium(
            mapa,
            height=625,
            use_container_width=True,
            key=f"detalle_{mid}_{base}",
            returned_objects=[]
        )

        st.caption(
            "Pasa el cursor sobre los polígonos "
            "para identificar las clases SENAMHI."
        )

    with datos_col:
        st.markdown(
            "#### Distribución de clasificación climática"
        )

        if distribucion.empty:
            st.info(
                "No se encontraron categorías para "
                "esta microcuenca."
            )
        else:
            plot = distribucion.copy()
            plot["COLOR"] = plot.apply(
                lambda r: color_clima(
                    r["CODIGO"], r["TIPO_REG"]
                ),
                axis=1
            )
            plot["ETIQUETA"] = plot["CODIGO"]
            plot["PORC_TEXTO"] = plot[
                "PORC_MICRO"
            ].map(lambda v: f"{v:.2f} %")

            orden = plot["ETIQUETA"].tolist()

            barras = alt.Chart(plot).mark_bar(
                size=24,
                cornerRadiusEnd=3
            ).encode(
                x=alt.X(
                    "PORC_MICRO:Q",
                    title="Porcentaje de microcuenca (%)",
                    scale=alt.Scale(domain=[0, 113])
                ),
                y=alt.Y(
                    "ETIQUETA:N",
                    sort=orden,
                    title=None
                ),
                color=alt.Color(
                    "CODIGO:N",
                    scale=alt.Scale(
                        domain=plot["CODIGO"].tolist(),
                        range=plot["COLOR"].tolist()
                    ),
                    legend=None
                ),
                tooltip=[
                    "CODIGO:N",
                    "DESCRIPCIO:N",
                    "TIPO_REG:N",
                    alt.Tooltip(
                        "AREA_KM2:Q", format=".4f"
                    ),
                    alt.Tooltip(
                        "PORC_MICRO:Q", format=".2f"
                    )
                ]
            )

            etiquetas = alt.Chart(plot).mark_text(
                align="left",
                baseline="middle",
                dx=7,
                fontWeight="bold"
            ).encode(
                x=alt.X(
                    "PORC_MICRO:Q",
                    scale=alt.Scale(domain=[0, 113])
                ),
                y=alt.Y(
                    "ETIQUETA:N",
                    sort=orden
                ),
                text="PORC_TEXTO:N"
            )

            st.altair_chart(
                (barras + etiquetas).properties(
                    height=max(260, len(plot)*48)
                ),
                use_container_width=True
            )

            with st.expander(
                "Leyenda y distribución",
                expanded=True
            ):
                for _, r in plot.iterrows():
                    color = r["COLOR"]
                    etiqueta = html.escape(
                        str(r["CODIGO"])
                    )
                    st.markdown(
                        '<div class="legend-row">'
                        f'<span class="legend-swatch" '
                        f'style="background:{color}"></span>'
                        f'<span>{etiqueta} — '
                        f'<b>{r["PORC_MICRO"]:.2f}%</b>'
                        '</span></div>',
                        unsafe_allow_html=True
                    )

            tabla = distribucion.rename(columns={
                "CODIGO": "Código",
                "DESCRIPCIO": "Descripción",
                "TIPO_REG": "Tipo",
                "AREA_KM2": "Área (km²)",
                "PORC_MICRO": "Porcentaje (%)"
            })

            st.dataframe(
                tabla,
                hide_index=True,
                use_container_width=True
            )

            st.download_button(
                "Descargar distribución CSV",
                data=tabla.to_csv(
                    index=False
                ).encode("utf-8-sig"),
                file_name=f"clima_micro_{mid}.csv",
                mime="text/csv",
                use_container_width=True
            )

    st.divider()
    st.markdown("#### Variables climáticas · PISCO")
    st.caption(
        f"Precipitación: {registro['PERIODO_PP']}. Temperatura y PET: 1981-2016. "
        "Los valores corresponden a la microcuenca seleccionada."
    )

    a, b, c = st.columns(3)

    a.metric(
        "Precipitación media anual",
        f"{numero(registro['PP_ANUAL'])} mm/año",
        help=(
            "Cantidad media de precipitación acumulada "
            "durante un año en la microcuenca, "
            "considerando el periodo 1981-2025."
        )
    )

    b.metric(
        "Precipitación máxima mensual",
        f"{numero(registro['PP_MAX_MES'])} mm/mes",
        help=(
            "Precipitación del mes climatológicamente "
            "más lluvioso de la microcuenca. Se obtiene "
            "como el máximo de los 12 promedios mensuales "
            "del periodo 1981-2025. No representa "
            "un evento extremo histórico."
        )
    )

    c.metric(
        "Precipitación mínima mensual",
        f"{numero(registro['PP_MIN_MES'])} mm/mes",
        help=(
            "Precipitación del mes climatológicamente "
            "más seco de la microcuenca. Se obtiene "
            "como el mínimo de los 12 promedios mensuales "
            "del periodo 1981-2025. No representa "
            "un evento extremo histórico."
        )
    )

    a, b, c = st.columns(3)

    a.metric(
        "Temperatura máxima media",
        f"{numero(registro['TMAX_MED'])} °C",
        help=(
            "Promedio de la temperatura máxima del aire "
            "durante el periodo de análisis. "
            "No representa la temperatura máxima extrema."
        )
    )

    b.metric(
        "Temperatura mínima media",
        f"{numero(registro['TMIN_MED'])} °C",
        help=(
            "Promedio de la temperatura mínima del aire "
            "durante el periodo de análisis. "
            "No representa la temperatura mínima extrema."
        )
    )
    c.metric(
        "Evapotranspiración potencial media anual (PET)",
        f"{numero(registro['ETO_ANUAL'])} mm/año",
        help=(
            "PET media anual estimada a partir del producto "
            "PISCO PET de SENAMHI, periodo 1981-2016. "
            "Se interpreta provisionalmente como acumulado "
            "anual en mm/año. Los valores mensuales parecen "
            "representar acumulados mensuales, aunque el "
            "NetCDF original declara unidades mm/day."
        )
    )



    st.caption("Fuente de precipitación: [Gutierrez et al. (2026), PISCOp v3.0](https://doi.org/10.3390/hydrology13110306).")
    st.markdown("#### Ciclo anual de precipitación")
    st.caption(
        "Precipitación media mensual de la microcuenca "
        "según PISCOp v3.0 (1981-2025). "
        "Los valores representan promedios climatológicos."
    )

    datos_pp = leer_pp_mensual(
        str(BD),
        BD.stat().st_mtime,
        mid
    )

    if not datos_pp.empty:

        meses_pp = [
            ("PP_ENE", "Enero", 1),
            ("PP_FEB", "Febrero", 2),
            ("PP_MAR", "Marzo", 3),
            ("PP_ABR", "Abril", 4),
            ("PP_MAY", "Mayo", 5),
            ("PP_JUN", "Junio", 6),
            ("PP_JUL", "Julio", 7),
            ("PP_AGO", "Agosto", 8),
            ("PP_SEP", "Septiembre", 9),
            ("PP_OCT", "Octubre", 10),
            ("PP_NOV", "Noviembre", 11),
            ("PP_DIC", "Diciembre", 12)
        ]

        registro_pp = datos_pp.iloc[0]

        df_grafico = pd.DataFrame([
            {
                "MES": nombre,
                "ORDEN": orden,
                "PP_MM": float(registro_pp[campo])
            }
            for campo, nombre, orden in meses_pp
        ])

        idx_max = df_grafico["PP_MM"].idxmax()
        idx_min = df_grafico["PP_MM"].idxmin()

        mes_max = df_grafico.loc[idx_max, "MES"]
        mes_min = df_grafico.loc[idx_min, "MES"]

        valor_max = df_grafico.loc[idx_max, "PP_MM"]
        valor_min = df_grafico.loc[idx_min, "PP_MM"]

        df_grafico["CONDICION"] = "Otros meses"
        df_grafico.loc[idx_max, "CONDICION"] = "Mes más lluvioso"
        df_grafico.loc[idx_min, "CONDICION"] = "Mes más seco"

        grafico = (
            alt.Chart(df_grafico)
            .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
            .encode(
                x=alt.X(
                    "MES:N",
                    sort=[
                        "Enero", "Febrero", "Marzo",
                        "Abril", "Mayo", "Junio",
                        "Julio", "Agosto", "Septiembre",
                        "Octubre", "Noviembre", "Diciembre"
                    ],
                    title="Mes"
                ),
                y=alt.Y(
                    "PP_MM:Q",
                    title="Precipitación (mm/mes)"
                ),
                color=alt.Color(
                    "CONDICION:N",
                    scale=alt.Scale(
                        domain=[
                            "Otros meses",
                            "Mes más lluvioso",
                            "Mes más seco"
                        ],
                        range=[
                            "#60A5FA",
                            "#2563EB",
                            "#F59E0B"
                        ]
                    ),
                    title="Clasificación"
                ),
                tooltip=[
                    alt.Tooltip("MES:N", title="Mes"),
                    alt.Tooltip(
                        "PP_MM:Q",
                        title="Precipitación (mm)",
                        format=".2f"
                    ),
                    alt.Tooltip(
                        "CONDICION:N",
                        title="Condición"
                    )
                ]
            )
            .properties(height=300)
        )

        st.altair_chart(
            grafico,
            use_container_width=True
        )

        col_lluvioso, col_seco = st.columns(2)

        col_lluvioso.metric(
            "Mes climatológicamente más lluvioso",
            mes_max,
            f"{valor_max:.2f} mm/mes",
            delta_color="off"
        )

        col_seco.metric(
            "Mes climatológicamente más seco",
            mes_min,
            f"{valor_min:.2f} mm/mes",
            delta_color="off"
        )

        with st.expander(
            "Consultar tabla mensual de precipitación",
            expanded=False
        ):
            st.dataframe(
                df_grafico[
                    ["MES", "PP_MM", "CONDICION"]
                ].rename(
                    columns={
                        "MES": "Mes",
                        "PP_MM": "Precipitación (mm/mes)",
                        "CONDICION": "Clasificación"
                    }
                ),
                hide_index=True,
                use_container_width=True
            )

    else:
        st.info(
            "No se encontraron valores mensuales "
            "de precipitación para esta microcuenca."
        )

    st.divider()
    st.markdown("#### Clasificación climática predominante")

    predominante = registro["CLIMA_PRED"]
    descripcion = registro["DESC_CLIMA_PRED"]

    if pd.notna(predominante):
        st.write("**Código SENAMHI:**", predominante)
        if pd.notna(descripcion):
            st.write("**Descripción:**", descripcion)
    else:
        st.info(
            "Esta microcuenca no tiene un clima "
            "predominante asignado. Su superficie "
            "puede corresponder a una cobertura especial."
        )

    with st.expander(
        "Información técnica y control de calidad",
        expanded=False
    ):
        st.write(
            "Fuente climática: SENAMHI. "
            "Variables: PISCO y PET mensual. "
            "Las coberturas especiales no representan "
            "tipos climáticos."
        )
        st.write(
            "Estado de clasificación:",
            registro["ESTADO"]
        )
        st.write(
            "Porcentaje sin clasificación:",
            f"{numero(registro['PORC_SIN_CLIMA'], 4)} %"
        )
        control = leer_control(
            str(BD), BD.stat().st_mtime, mid
        )
        st.dataframe(
            control,
            hide_index=True,
            use_container_width=True
        )

    columnas_exportar = [
        c for c in subset.columns if c != "geometry"
    ]
    ficha = pd.DataFrame(
        [registro[columnas_exportar].to_dict()]
    )
    st.download_button(
        "Descargar ficha climática CSV",
        data=ficha.to_csv(
            index=False
        ).encode("utf-8-sig"),
        file_name=f"ficha_climatica_{mid}.csv",
        mime="text/csv"
    )
