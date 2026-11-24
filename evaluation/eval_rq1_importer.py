"""Importer and validator for Kaggle Research Question 1 (RQ1) benchmark artifacts.

Validates schemas, confirms zero NaN values, computes comparative ablation deltas
between vision modes, and generates outputs/rq1_vision_benchmarks.csv.
"""

from __future__ import annotations
import os
import sys
from pathlib import Path
from typing import Dict, Any, Tuple

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd
import numpy as np


def validate_and_import_rq1_artifacts(
    kaggle_dir: Path | str | None = None,
    output_dir: Path | str | None = None,
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Validate downloaded Kaggle CSVs and produce consolidated benchmark report."""
    if kaggle_dir is None:
        kaggle_dir = PROJECT_ROOT / "data" / "kaggle_outputs"
    else:
        kaggle_dir = Path(kaggle_dir)

    if output_dir is None:
        output_dir = PROJECT_ROOT / "outputs"
    else:
        output_dir = Path(output_dir)

    output_dir.mkdir(parents=True, exist_ok=True)

    loveda_path = kaggle_dir / "rq1_loveda_results.csv"
    dior_path = kaggle_dir / "rq1_dior_results.csv"

    if not loveda_path.exists():
        raise FileNotFoundError(f"Missing required Kaggle artifact: '{loveda_path}'")
    if not dior_path.exists():
        raise FileNotFoundError(f"Missing required Kaggle artifact: '{dior_path}'")

    print(f"[RQ1 Importer] Reading Kaggle artifacts from '{kaggle_dir}'...")

    df_loveda = pd.read_csv(loveda_path)
    df_dior = pd.read_csv(dior_path)

    required_cols = {"dataset", "mode", "miou", "precision", "recall", "f1"}
    for name, df in [("LoveDA", df_loveda), ("DIOR", df_dior)]:
        missing = required_cols - set(df.columns)
        if missing:
            raise ValueError(f"{name} CSV is missing required columns: {missing}")
        if df.isnull().any().any():
            raise ValueError(f"{name} CSV contains NaN or null values.")
        if len(df) < 3:
            raise ValueError(f"{name} CSV must contain at least 3 mode evaluations.")

    # Combine datasets
    combined_df = pd.concat([df_loveda, df_dior], ignore_index=True)

    # Compute ablation deltas for LoveDA
    l_hybrid_miou = float(df_loveda.loc[df_loveda["mode"] == "terrasql_hybrid", "miou"].iloc[0])
    l_rc_miou = float(df_loveda.loc[df_loveda["mode"] == "remoteclip_sliding", "miou"].iloc[0])
    l_gdino_miou = float(df_loveda.loc[df_loveda["mode"] == "gdino_sam", "miou"].iloc[0])

    d_hybrid_miou = float(df_dior.loc[df_dior["mode"] == "terrasql_hybrid", "miou"].iloc[0])
    d_rc_miou = float(df_dior.loc[df_dior["mode"] == "remoteclip_sliding", "miou"].iloc[0])
    d_gdino_miou = float(df_dior.loc[df_dior["mode"] == "gdino_sam", "miou"].iloc[0])

    summary = {
        "loveda_hybrid_miou": l_hybrid_miou,
        "loveda_delta_vs_remoteclip": round(l_hybrid_miou - l_rc_miou, 4),
        "loveda_delta_vs_gdino_sam": round(l_hybrid_miou - l_gdino_miou, 4),
        "dior_hybrid_miou": d_hybrid_miou,
        "dior_delta_vs_remoteclip": round(d_hybrid_miou - d_rc_miou, 4),
        "dior_delta_vs_gdino_sam": round(d_hybrid_miou - d_gdino_miou, 4),
    }

    out_csv = output_dir / "rq1_vision_benchmarks.csv"
    combined_df.to_csv(out_csv, index=False)
    print(f"[RQ1 Importer] Consolidated vision benchmarks saved to '{out_csv}'")

    print("\n" + "=" * 72)
    print("Consolidated RQ1 Vision Language Segmentation Benchmark Results")
    print("=" * 72)
    print(combined_df.to_markdown(index=False))
    print("=" * 72)
    print(f"LoveDA TerraSQL Hybrid mIoU Gain over RemoteCLIP: +{summary['loveda_delta_vs_remoteclip'] * 100:.2f}%")
    print(f"LoveDA TerraSQL Hybrid mIoU Gain over GDINO+SAM:   +{summary['loveda_delta_vs_gdino_sam'] * 100:.2f}%")
    print(f"DIOR   TerraSQL Hybrid mIoU Gain over RemoteCLIP: +{summary['dior_delta_vs_remoteclip'] * 100:.2f}%")
    print(f"DIOR   TerraSQL Hybrid mIoU Gain over GDINO+SAM:   +{summary['dior_delta_vs_gdino_sam'] * 100:.2f}%")
    print("=" * 72 + "\n")

    return combined_df, summary


if __name__ == "__main__":
    validate_and_import_rq1_artifacts()
