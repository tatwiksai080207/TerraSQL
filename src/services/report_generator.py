from __future__ import annotations

import base64
import html
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from xml.sax.saxutils import escape as xml_escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Image as RLImage, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import text

from db.connection import get_admin_engine, get_readonly_engine
from src.agent.association_miner import SpatialAssociationRuleMiner
from src.config import settings


def generate_aoi_report(
    aoi_id: str,
    fmt: str = "pdf",
    project_title: str = "TerraSQL 2.0 Spatial Intelligence Report",
    map_screenshot_data_url: Optional[str] = None,
) -> tuple[Path, str, str]:
    """Generate structured PDF or HTML analytical report populated solely with verified database calculations."""
    ro = get_readonly_engine()
    with ro.connect() as conn:
        aoi = conn.execute(
            text(
                """
                SELECT aoi_id, name, source_type, gsd_meters, utm_epsg,
                       ST_XMin(bbox_4326) AS minx, ST_YMin(bbox_4326) AS miny,
                       ST_XMax(bbox_4326) AS maxx, ST_YMax(bbox_4326) AS maxy,
                       ROUND((ST_Area(bbox_utm) / 1000000.0)::numeric, 4) AS area_sqkm
                FROM aois WHERE aoi_id = :aoi;
                """
            ),
            {"aoi": aoi_id},
        ).fetchone()
        if not aoi:
            raise ValueError(f"AOI '{aoi_id}' not found.")

        vlm_stats = conn.execute(
            text(
                """
                SELECT class_label, cleaning_mode, COUNT(*) AS cnt,
                       ROUND(SUM(area_sqm)::numeric, 1) AS total_area,
                       ROUND(AVG(area_sqm)::numeric, 1) AS mean_area,
                       ROUND(AVG(confidence)::numeric, 3) AS mean_conf
                FROM vlm_extracted_features
                WHERE aoi_id = :aoi
                GROUP BY class_label, cleaning_mode
                ORDER BY cnt DESC;
                """
            ),
            {"aoi": aoi_id},
        ).fetchall()

        imagery = conn.execute(
            text(
                """
                SELECT provider, collection_name, item_id, acquired_at, gsd_meters, band_names
                FROM imagery_assets
                WHERE aoi_id = :aoi
                ORDER BY is_active DESC, created_at DESC LIMIT 3;
                """
            ),
            {"aoi": aoi_id},
        ).fetchall()

    rules = []
    if vlm_stats:
        rules = SpatialAssociationRuleMiner().mine_rules(
            aoi_id=aoi_id,
            target_label=vlm_stats[0].class_label,
            reference_layers=["osm_waterways", "osm_roads"],
            distance_meters=500.0,
        )

    report_dir = Path(settings.REPORTS_DIR)
    report_dir.mkdir(parents=True, exist_ok=True)
    rep_id = uuid.uuid4().hex[:8]
    generated_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    screenshot_path: Optional[Path] = None
    if map_screenshot_data_url and "," in map_screenshot_data_url:
        try:
            b64_part = map_screenshot_data_url.split(",", 1)[1]
            img_bytes = base64.b64decode(b64_part)
            screenshot_path = report_dir / f"{aoi_id}_{rep_id}_map.png"
            screenshot_path.write_bytes(img_bytes)
        except Exception:
            screenshot_path = None

    limitations_note = (
        "All area, perimeter, and distance measurements are computed in metric UTM "
        f"EPSG:{aoi.utm_epsg} inside PostGIS. Extracted object boundaries are open vocabulary "
        "vision segmentations (GroundingDINO-base + SAM-vit-base + RemoteCLIP ViT-L-14) and "
        "should be verified against ground truth for regulatory engineering use."
    )

    if fmt.strip().lower() == "html":
        out_html = report_dir / f"{aoi_id}_report_{rep_id}.html"
        img_tag = (
            f'<img src="data:image/png;base64,{base64.b64encode(screenshot_path.read_bytes()).decode()}" style="max-width:100%;border-radius:8px;margin:16px 0;" />'
            if screenshot_path
            else ""
        )
        rows_html = "".join(
            f"<tr><td>{html.escape(r.class_label)}</td><td>{html.escape(r.cleaning_mode)}</td>"
            f"<td>{r.cnt}</td><td>{r.total_area} m²</td><td>{r.mean_area} m²</td><td>{r.mean_conf}</td></tr>"
            for r in vlm_stats
        ) or "<tr><td colspan='6'>No VLM features extracted yet.</td></tr>"
        rules_html = "".join(
            f"<li><strong>{html.escape(r.antecedent)} => {html.escape(r.consequent)}</strong> ({html.escape(r.predicate)}): {html.escape(r.interpretation)}</li>"
            for r in rules
        ) or "<li>No spatial association rules computed.</li>"
        src_html = "".join(
            f"<li>{html.escape(s.provider)} / {html.escape(s.collection_name or '')} · {html.escape(s.item_id or '')} ({s.gsd_meters} m/px)</li>"
            for s in imagery
        ) or f"<li>Source: {html.escape(aoi.source_type)} ({aoi.gsd_meters:.2f} m/px)</li>"

        doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{html.escape(project_title)}</title>
<style>body{{font-family:Inter,Arial,sans-serif;max-width:920px;margin:40px auto;color:#0f172a;line-height:1.5}}
table{{width:100%;border-collapse:collapse;margin:16px 0}}th,td{{border:1px solid #cbd5e1;padding:8px;text-align:left;font-size:13px}}
th{{background:#f1f5f9}}.meta{{background:#f8fafc;padding:12px 16px;border-left:4px solid #10b981}}</style></head>
<body><h1>{html.escape(project_title)}</h1>
<div class="meta"><strong>AOI:</strong> {html.escape(aoi.name)} ({html.escape(aoi.aoi_id)})<br/>
<strong>CRS:</strong> UTM EPSG:{aoi.utm_epsg} · <strong>Area:</strong> {aoi.area_sqkm} km² · <strong>Generated:</strong> {generated_utc}</div>
{img_tag}
<h2>Data Sources & Provenance</h2><ul>{src_html}</ul>
<h2>Extracted Feature Inventory</h2><table><thead><tr><th>Class</th><th>Cleaning Engine</th><th>Count</th><th>Total Area</th><th>Mean Area</th><th>Mean Confidence</th></tr></thead><tbody>{rows_html}</tbody></table>
<h2>Spatial Association Findings</h2><ul>{rules_html}</ul>
<h2>Confidence & Methodological Limitations</h2><p>{html.escape(limitations_note)}</p></body></html>"""
        out_html.write_text(doc, encoding="utf-8")
        return out_html, f"{aoi_id}_report.html", "text/html"

    # Real PDF generation using ReportLab
    out_pdf = report_dir / f"{aoi_id}_report_{rep_id}.pdf"
    pdf = SimpleDocTemplate(str(out_pdf), pagesize=letter)
    styles = getSampleStyleSheet()
    story: List[Any] = [
        Paragraph(xml_escape(project_title), styles["Title"]),
        Spacer(1, 8),
        Paragraph(
            f"<b>Study Area:</b> {xml_escape(str(aoi.name))} ({xml_escape(str(aoi.aoi_id))}) | <b>UTM CRS:</b> EPSG:{aoi.utm_epsg} | "
            f"<b>Area:</b> {aoi.area_sqkm} km^2 | <b>Generated:</b> {xml_escape(generated_utc)}",
            styles["Normal"],
        ),
        Spacer(1, 12),
    ]

    if screenshot_path and screenshot_path.exists():
        story.append(RLImage(str(screenshot_path), width=460, height=260))
        story.append(Spacer(1, 12))

    story.append(Paragraph("Imagery &amp; Data Sources", styles["Heading2"]))
    if imagery:
        for s in imagery:
            story.append(
                Paragraph(
                    f"- {xml_escape(str(s.provider))} / {xml_escape(str(s.collection_name))} ({xml_escape(str(s.item_id))}, {s.gsd_meters} m/px)",
                    styles["Normal"],
                )
            )
    else:
        story.append(Paragraph(f"- {xml_escape(str(aoi.source_type))} ({aoi.gsd_meters:.2f} m/px)", styles["Normal"]))
    story.append(Spacer(1, 12))

    story.append(Paragraph("Detected Object Statistics", styles["Heading2"]))
    tbl_data = [["Class", "Cleaning Engine", "Count", "Total Area (m^2)", "Mean Area (m^2)", "Mean Conf"]]
    for r in vlm_stats:
        tbl_data.append([str(r.class_label), str(r.cleaning_mode), str(r.cnt), str(r.total_area), str(r.mean_area), str(r.mean_conf)])
    if len(tbl_data) == 1:
        tbl_data.append(["None", "-", "0", "0", "0", "-"])
    tbl = Table(tbl_data, repeatRows=1)
    tbl.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
        ])
    )
    story.append(tbl)
    story.append(Spacer(1, 12))

    story.append(Paragraph("Spatial Association Rules", styles["Heading2"]))
    for rule in rules:
        story.append(Paragraph(f"- {xml_escape(str(rule.interpretation))}", styles["Normal"]))
    if not rules:
        story.append(Paragraph("- No spatial association rules computed.", styles["Normal"]))

    story.append(Spacer(1, 12))
    story.append(Paragraph("Methodology, Confidence &amp; Limitations", styles["Heading2"]))
    story.append(Paragraph(xml_escape(limitations_note), styles["Normal"]))
    pdf.build(story)
    return out_pdf, f"{aoi_id}_report.pdf", "application/pdf"
