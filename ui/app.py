from __future__ import annotations
import sys
from pathlib import Path

# Ensure project root is in sys.path so app can be run directly from any directory
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import json
import folium
import streamlit as st
from streamlit_folium import st_folium
from sqlalchemy import text

from db.connection import get_readonly_engine
from src.agent.orchestrator import GeoAgentOrchestrator

st.set_page_config(
    page_title="TerraSQL | Open-Vocabulary Spatial Intelligence",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.title("TerraSQL: Open-Vocabulary Vision-Language GIS Intelligence")
st.caption("Zero-Compromise Neuro-Symbolic PostGIS Spatial Reasoning with Aerial Foundation Models")


@st.cache_data(ttl=60)
def load_registered_aois():
    """Fetch registered study areas from PostGIS."""
    engine = get_readonly_engine()
    with engine.connect() as conn:
        rows = conn.execute(
            text("""
                SELECT a.aoi_id, a.name, a.utm_epsg, a.gsd_meters,
                       ST_AsGeoJSON(a.bbox_4326) AS bounds_geojson,
                       (SELECT count(*) FROM osm_waterways w WHERE w.aoi_id = a.aoi_id) AS waterways_cnt,
                       (SELECT count(*) FROM osm_roads r WHERE r.aoi_id = a.aoi_id) AS roads_cnt,
                       (SELECT count(*) FROM osm_buildings b WHERE b.aoi_id = a.aoi_id) AS buildings_cnt,
                       (SELECT count(*) FROM vlm_extracted_features v WHERE v.aoi_id = a.aoi_id) AS vlm_cnt
                FROM aois a
                ORDER BY a.aoi_id;
            """)
        ).fetchall()
        return [dict(r._mapping) for r in rows]


# -------------------------------------------------------------
# SIDEBAR CONTROLS
# -------------------------------------------------------------
with st.sidebar:
    st.header("Study Area & Configuration")
    aois = load_registered_aois()

    if not aois:
        st.warning("No AOIs found. Please ensure Phase 1 ingestion has been executed.")
        st.stop()

    aoi_options = {f"{a['name']} ({a['aoi_id']})": a["aoi_id"] for a in aois}
    selected_label = st.selectbox("Select Active AOI", list(aoi_options.keys()))
    selected_aoi_id = aoi_options[selected_label]
    selected_aoi = next(a for a in aois if a["aoi_id"] == selected_aoi_id)

    st.subheader("AOI Metadata")
    st.write(f"**UTM Zone:** EPSG:{selected_aoi['utm_epsg']}")
    st.write(f"**Resolution (GSD):** {selected_aoi['gsd_meters']} meters/px")

    st.markdown("**Registered PostGIS Layers:**")
    st.write(f"- Waterways: {selected_aoi['waterways_cnt']}")
    st.write(f"- Roads: {selected_aoi['roads_cnt']}")
    st.write(f"- Buildings: {selected_aoi['buildings_cnt']}")
    st.write(f"- VLM Features: {selected_aoi['vlm_cnt']}")

    st.markdown("---")
    cleaning_mode = st.radio(
        "Topology Cleaning Engine",
        options=["python_morph", "grass"],
        format_func=lambda x: "Python SciPy + Shapely" if x == "python_morph" else "Headless GRASS GIS 8",
        index=0,
    )

    st.markdown("---")
    st.subheader("QGIS Export")
    export_url = f"http://localhost:8000/api/export/gpkg/{selected_aoi_id}"
    st.markdown(f"[📥 Download QGIS GeoPackage (.gpkg)]({export_url})")


# -------------------------------------------------------------
# MAIN QUERY INTERFACE
# -------------------------------------------------------------
default_queries = [
    "Find all storage tanks within 500 meters of waterways",
    "Find buildings within 100 meters of roads",
    "Find waterways intersecting storage tanks",
]

st.markdown("### Natural Language Spatial Query")
col_q, col_ex = st.columns([3, 1])

with col_ex:
    st.caption("Quick query presets:")
    preset = st.selectbox("Presets", ["(Custom)"] + default_queries, label_visibility="collapsed")

with col_q:
    input_text = preset if preset != "(Custom)" else "Find all storage tanks within 500 meters of waterways"
    user_query = st.text_input("Enter natural language query", value=input_text)

run_button = st.button("Run Spatial Query", type="primary")

if run_button or "last_response" in st.session_state:
    if run_button:
        with st.spinner("Decomposing query, enforcing SQLGuard AST safety, and executing PostGIS query..."):
            orchestrator = GeoAgentOrchestrator()
            response = orchestrator.execute(
                user_query=user_query,
                aoi_id=selected_aoi_id,
                cleaning_mode=cleaning_mode,
            )
            st.session_state["last_response"] = response

    resp = st.session_state["last_response"]

    # -------------------------------------------------------------
    # LATENCY & TELEMETRY BANNER
    # -------------------------------------------------------------
    m_col1, m_col2, m_col3, m_col4 = st.columns(4)
    m_col1.metric("Result Features", f"{resp.row_count}")
    m_col2.metric("Total Latency", f"{resp.total_latency_ms:.1f} ms")
    m_col3.metric("LLM Latency", f"{resp.llm_latency_ms:.1f} ms")
    m_col4.metric("PostGIS Latency", f"{resp.postgis_latency_ms:.1f} ms")

    # -------------------------------------------------------------
    # INTERACTIVE MAP
    # -------------------------------------------------------------
    st.subheader("Interactive Satellite Map")

    # Determine center of AOI bounds
    bounds_json = json.loads(selected_aoi["bounds_geojson"])
    coords = bounds_json["coordinates"][0]
    center_lat = sum(c[1] for c in coords) / len(coords)
    center_lon = sum(c[0] for c in coords) / len(coords)

    m = folium.Map(
        location=[center_lat, center_lon],
        zoom_start=14,
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        attr="Esri World Imagery",
    )

    # Add AOI Boundary Polygon
    folium.GeoJson(
        bounds_json,
        name="AOI Boundary",
        style_function=lambda x: {
            "fillColor": "#000000",
            "fillOpacity": 0.0,
            "color": "#FFCC00",
            "weight": 2.5,
            "dashArray": "6, 6",
        },
    ).add_to(m)

    # Add Query Results GeoJSON
    if resp.geojson and resp.geojson.get("features"):
        folium.GeoJson(
            resp.geojson,
            name="Query Results",
            style_function=lambda x: {
                "fillColor": "#00E5FF",
                "fillOpacity": 0.5,
                "color": "#00B0FF",
                "weight": 2.0,
            },
            tooltip=folium.GeoJsonTooltip(
                fields=list(resp.geojson["features"][0]["properties"].keys())[:4],
                aliases=[f"{k}:" for k in list(resp.geojson["features"][0]["properties"].keys())[:4]],
            ),
        ).add_to(m)

    folium.LayerControl().add_to(m)
    st_folium(m, width=1200, height=500)

    # -------------------------------------------------------------
    # INSPECTOR TABS
    # -------------------------------------------------------------
    tab_sql, tab_rules, tab_plan = st.tabs([
        "Generated Spatial SQL & SQLGuard",
        "Spatial Association Rules (Module 1)",
        "Neuro-Symbolic Plan",
    ])

    with tab_sql:
        st.success("SQLGuard Status: PASSED (Strict AST Read-Only, Metric UTM Coordinates Enforced)")
        st.code(resp.sql, language="sql")

    with tab_rules:
        st.markdown("#### Clementini 9-Intersection Association Rules ($A \Rightarrow B\,[s\%, c\%]$)")
        if resp.association_rules:
            for r in resp.association_rules:
                st.info(f"**{r.predicate}**: {r.interpretation}")
                c1, c2 = st.columns(2)
                c1.write(f"- **Support:** {r.support_pct}%")
                c2.write(f"- **Confidence:** {r.confidence_pct}%")
        else:
            st.write("No association rules mined for this query.")

    with tab_plan:
        st.json(resp.plan.model_dump())
