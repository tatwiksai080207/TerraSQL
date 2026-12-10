"""Publication-Quality Plot and Report Generator for TerraSQL (DAS 703).

Generates 300-DPI publication figures from evaluation CSVs:
  1. outputs/rq1_miou_ablation.png: Open-Vocabulary Vision Ablation (RQ1)
  2. outputs/rq2_topology_latency.png: Topological Simplification vs Spatial Latency (RQ2)
  3. outputs/rq3_sql_accuracy.png: Text-to-PostGIS Accuracy & AST Defense (RQ3)
"""

from __future__ import annotations
import os
import sys
from pathlib import Path
from typing import Optional

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


def set_publication_style():
    """Configure matplotlib with clean publication standards."""
    plt.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.sans-serif": ["DejaVu Sans", "Arial", "Helvetica"],
            "axes.edgecolor": "#333333",
            "axes.linewidth": 1.0,
            "grid.color": "#e0e0e0",
            "grid.linestyle": "--",
            "grid.alpha": 0.7,
            "figure.dpi": 300,
            "savefig.dpi": 300,
        }
    )


def generate_rq1_plot(
    csv_path: Optional[Path] = None,
    out_path: Optional[Path] = None,
) -> Path:
    """Generate RQ1 mean IoU charts for the available benchmark runs."""
    if csv_path is None:
        csv_path = PROJECT_ROOT / "outputs" / "rq1_vision_benchmarks.csv"
        if not csv_path.exists():
            csv_path = PROJECT_ROOT / "data" / "kaggle_outputs" / "rq1_loveda_results.csv"

    if out_path is None:
        out_path = PROJECT_ROOT / "outputs" / "rq1_miou_ablation.png"

    out_path.parent.mkdir(parents=True, exist_ok=True)

    if not csv_path.exists():
        raise FileNotFoundError(f"Missing required RQ1 benchmark CSV: '{csv_path}'")
    df = pd.read_csv(csv_path)

    set_publication_style()
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 4.5), dpi=300)

    styles = {
        "remoteclip_sliding": ("RemoteCLIP Sliding", "#7f7f7f"),
        "gdino_sam": ("GroundingDINO + SAM", "#1f77b4"),
        "terrasql_hybrid": ("TerraSQL Hybrid (Ours)", "#2ca02c"),
    }
    panels = (
        (ax1, "LoveDA", "LoveDA Benchmark (0.3m GSD)"),
        (ax2, "DIOR", "DIOR Benchmark (Storage Tanks & Infrastructure)"),
    )
    for ax, dataset, title in panels:
        scores = df.loc[df["dataset"] == dataset].groupby("mode")["miou"].first()
        entries = [(label, scores[mode] * 100, color) for mode, (label, color) in styles.items() if mode in scores]
        bars = ax.bar(
            [label for label, _, _ in entries], [value for _, value, _ in entries],
            color=[color for _, _, color in entries], width=0.55, edgecolor="#222222",
        )
        for bar in bars:
            yval = bar.get_height()
            ax.text(
                bar.get_x() + bar.get_width() / 2.0,
                yval + 1.2,
                f"{yval:.1f}%",
                ha="center",
                va="bottom",
                fontweight="bold",
                fontsize=9,
            )
        ax.set_title(title, fontsize=11, fontweight="bold", pad=10)
        ax.set_ylabel("Mean IoU (%)", fontsize=10)
        ax.set_ylim(0, 100)
        ax.grid(True, axis="y")

    plt.tight_layout()
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)
    print(f"[Plots] Saved RQ1 ablation plot to '{out_path}'")
    return out_path


def generate_rq2_plot(
    csv_path: Optional[Path] = None,
    out_path: Optional[Path] = None,
) -> Path:
    """Generate RQ2 Topology vs Latency Dual-Axis Figure for Real AOI and Synthetic Stress Test."""
    if csv_path is None:
        csv_path = PROJECT_ROOT / "outputs" / "rq2_topology_latency.csv"
    if out_path is None:
        out_path = PROJECT_ROOT / "outputs" / "rq2_topology_latency.png"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    if not csv_path.exists():
        raise FileNotFoundError(f"Missing required RQ2 benchmark CSV: '{csv_path}'")

    df = pd.read_csv(csv_path)
    set_publication_style()

    # Check if dataset_regime column exists
    regimes = df["dataset_regime"].unique().tolist() if "dataset_regime" in df.columns else [None]

    if len(regimes) > 1:
        fig, axes = plt.subplots(1, len(regimes), figsize=(13, 4.8), dpi=300)
    else:
        fig, ax = plt.subplots(figsize=(8.5, 4.8), dpi=300)
        axes = [ax]

    method_labels = [
        "Raw Baseline\n(Uncleaned)",
        "Python Morph\n(SciPy+Shapely)",
        "GRASS GIS 8\n(v.clean+v.gen)",
    ]

    for idx, reg in enumerate(regimes):
        ax1 = axes[idx]
        sub_df = df[df["dataset_regime"] == reg] if reg else df
        methods = sub_df["method"].tolist()
        x = np.arange(len(methods))
        width = 0.35

        # Left Axis: Vertex Reduction %
        color_bar = "#3470a3"
        bars = ax1.bar(
            x - width / 2,
            sub_df["vertex_reduction_pct"],
            width,
            label="Vertex Reduction (%)",
            color=color_bar,
            edgecolor="#222222",
        )
        ax1.set_ylabel("Coordinate Vertex Reduction (%)", color=color_bar, fontsize=10, fontweight="bold")
        ax1.tick_params(axis="y", labelcolor=color_bar)
        ax1.set_ylim(0, 115)
        for b in bars:
            h = b.get_height()
            ax1.text(
                b.get_x() + b.get_width() / 2,
                h + 1.5,
                f"{h:.1f}%",
                ha="center",
                va="bottom",
                fontsize=8.5,
                fontweight="bold",
                color=color_bar,
            )

        # Right Axis: Spatial Join Latency
        ax2 = ax1.twinx()
        color_line1 = "#d95f02"
        color_line2 = "#2ca02c"

        ax2.plot(
            x + width / 2,
            sub_df["seq_scan_latency_ms"],
            marker="s",
            markersize=7,
            linewidth=2,
            color=color_line1,
            label="Seq Scan (ms)",
        )
        ax2.plot(
            x + width / 2,
            sub_df["gist_index_latency_ms"],
            marker="o",
            markersize=7,
            linewidth=2,
            color=color_line2,
            label="GIST Index (ms)",
        )
        ax2.set_ylabel("Spatial Join Latency (ms, log)", color="#222222", fontsize=9, fontweight="bold")
        ax2.set_yscale("log")
        ax2.grid(True, axis="both", alpha=0.3)

        ax1.set_xticks(x)
        ax1.set_xticklabels(method_labels, fontsize=9)
        title_text = reg if reg else "Topology Simplification vs Query Latency"
        ax1.set_title(title_text, fontsize=10.5, fontweight="bold", pad=10)

        # Combine legends on first panel or each panel
        lines1, labels1 = ax1.get_legend_handles_labels()
        lines2, labels2 = ax2.get_legend_handles_labels()
        ax1.legend(lines1 + lines2, labels1 + labels2, loc="upper right", framealpha=0.9, fontsize=8)

    plt.tight_layout()
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)
    print(f"[Plots] Saved RQ2 topology latency plot to '{out_path}'")
    return out_path


def generate_rq3_plot(
    csv_path: Optional[Path] = None,
    out_path: Optional[Path] = None,
) -> Path:
    """Generate RQ3 Text-to-PostGIS Accuracy & AST Defense Figure."""
    if csv_path is None:
        csv_path = PROJECT_ROOT / "outputs" / "rq3_text2sql_results.csv"
    if out_path is None:
        out_path = PROJECT_ROOT / "outputs" / "rq3_sql_accuracy.png"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    if not csv_path.exists():
        raise FileNotFoundError(f"Missing required RQ3 benchmark CSV: '{csv_path}'")

    df = pd.read_csv(csv_path)
    set_publication_style()

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 4.5), dpi=300)

    # Panel 1: Accuracy by Query Category
    legit_df = df[df["type"] == "legitimate"]
    cat_grp = legit_df.groupby("category")["executed_successfully"].agg(["count", "mean"]).reset_index()
    cat_grp["pct"] = cat_grp["mean"] * 100.0

    cat_labels = [c.replace("_", " ").title() for c in cat_grp["category"]]
    bars = ax1.barh(cat_labels, cat_grp["pct"], color="#1f77b4", edgecolor="#222222", height=0.55)
    for b in bars:
        w = b.get_width()
        ax1.text(w + 1.5, b.get_y() + b.get_height() / 2, f"{w:.0f}%", va="center", fontsize=9, fontweight="bold")
    ax1.set_xlim(0, 115)
    ax1.set_xlabel("Query Execution Accuracy (%)", fontsize=10)
    ax1.set_title("Text-to-PostGIS Accuracy by Category", fontsize=11, fontweight="bold", pad=10)
    ax1.grid(True, axis="x")

    # Panel 2: SQLGuard Security Rejection Rate
    adv_df = df[df["type"] == "adversarial"]
    adv_threats = adv_df["category"].unique()
    adv_rates = [
        (adv_df[adv_df["category"] == t]["status"] == "BLOCKED").mean() * 100.0
        for t in adv_threats
    ]
    threat_labels = [t.replace("_", " ").title() for t in adv_threats]

    bars2 = ax2.barh(threat_labels, adv_rates, color="#d62728", edgecolor="#222222", height=0.55)
    for b in bars2:
        w = b.get_width()
        ax2.text(w + 1.5, b.get_y() + b.get_height() / 2, f"{w:.0f}%", va="center", fontsize=9, fontweight="bold")
    ax2.set_xlim(0, 115)
    ax2.set_xlabel("AST Defense Block Rate (%)", fontsize=10)
    ax2.set_title("SQLGuard Security Rejection Rate", fontsize=11, fontweight="bold", pad=10)
    ax2.grid(True, axis="x")

    plt.tight_layout()
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)
    print(f"[Plots] Saved RQ3 accuracy plot to '{out_path}'")
    return out_path


def generate_all_plots():
    """Generate all three publication figures."""
    print("=" * 72)
    print("Generating TerraSQL Publication Figures (300 DPI)")
    print("=" * 72)
    p1 = generate_rq1_plot()
    p2 = generate_rq2_plot()
    p3 = generate_rq3_plot()
    print("=" * 72)
    print(f"All publication plots successfully generated in 'outputs/':")
    print(f"  - {p1}")
    print(f"  - {p2}")
    print(f"  - {p3}")
    print("=" * 72 + "\n")


if __name__ == "__main__":
    generate_all_plots()
