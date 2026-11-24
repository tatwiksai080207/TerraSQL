# TerraSQL Research Question 1 Kaggle Execution Guide

This document provides step by step instructions for executing the Research Question 1 (RQ1) vision ablation benchmark on Kaggle Free GPU infrastructure.

The script strictly executes full flagship models (GroundingDINO base, SAM vit base, and RemoteCLIP ViT L 14) on real satellite imagery without any synthetic fallbacks, heuristics, or simulations.

---

## Prerequisites

1. A registered account on Kaggle (https://www.kaggle.com).
2. Verified phone number under Kaggle Account Settings (required to activate GPU accelerators and outbound Internet connectivity).

---

## Execution Steps

### Step 1: Create a New Kaggle Notebook
1. Navigate to https://www.kaggle.com/code.
2. Click the **New Notebook** button.

### Step 2: Configure Notebook Hardware and Connectivity
In the right sidebar panel under **Notebook options**:
1. **Accelerator**: Select **GPU T4 x2** (or **GPU P100**).
2. **Internet**: Toggle to **On** (mandatory for downloading model weights from Hugging Face Hub).
3. **Language**: Python.

### Step 3: Attach Real Satellite Benchmark Datasets
In the right sidebar panel, click **+ Add Input** (or the search bar at the top right of the notebook):
1. **LoveDA Dataset**:
   - In the search bar, search for: `alienxc137/loveda-satellite-images-semantic-segmentation`
   - (Alternative mirror: `rostislavotyrba/loveda`)
   - Click the plus (+) icon to attach it.
   - The script recursively scans `/kaggle/input/` and auto-discovers LoveDA images and ground truth masks wherever mounted.
2. **DIOR Dataset**:
   - In the search bar, search for: `larbisck/dior-dataset`
   - Click the plus (+) icon to attach it.
   - The script recursively scans `/kaggle/input/` and auto-discovers DIOR images and XML annotations regardless of folder name.

### Step 4: Insert the Benchmark Code
1. Open the local file `kaggle/kaggle_rq1_benchmark.py` in any text editor.
2. Copy the entire file contents.
3. Paste the contents directly into Cell 1 of your Kaggle notebook.

### Step 5: Execute the Benchmark
1. Run Cell 1 (`Shift + Enter`).
2. The benchmark will evaluate 50 real LoveDA scenes for building segmentation and 50 real DIOR scenes for storage tank detection.
3. For each real scene, it executes:
   - Mode 1 (`remoteclip_sliding`): Sliding window RemoteCLIP ViT L 14 patch scoring.
   - Mode 2 (`gdino_sam`): GroundingDINO base detection proposals segmented into binary masks by SAM vit base.
   - Mode 3 (`terrasql_hybrid`): GroundingDINO proposals + SAM masks reranked with RemoteCLIP dual crop positive and negative prompt ensembles.
4. GPU latency is measured using `torch.cuda.synchronize()` before and after forward passes.
5. True pixel level binary metrics are computed against ground truth label masks.
6. Execution time is approximately 15 to 25 minutes on GPU T4 x2.

### Step 6: Download the Generated Output Files
Once execution completes, navigate to the **Output** section in the right sidebar under `/kaggle/working`:
1. Download `rq1_loveda_results.csv`
2. Download `rq1_dior_results.csv`
3. Download `rq1_qualitative_grid.png`

### Step 7: Place Downloaded Files in the Workspace
Place the three downloaded files directly into the local project directory:
`c:\Projects\GIS\data\kaggle_outputs\`

Verify that the following file paths exist:
- `c:\Projects\GIS\data\kaggle_outputs\rq1_loveda_results.csv`
- `c:\Projects\GIS\data\kaggle_outputs\rq1_dior_results.csv`
- `c:\Projects\GIS\data\kaggle_outputs\rq1_qualitative_grid.png`

---

## Expected Genuine Output Characteristics

Unlike simulated data, genuine zero shot vision evaluation on aerial imagery displays mathematically consistent characteristics:
- **Mean IoU:** Realistic zero shot aerial segmentation typically achieves 0.35 to 0.70 mIoU depending on target complexity.
- **Inference Latency:** Genuine deep neural network inference on GPU requires 250 to 900 ms per image (combining GroundingDINO transformer passes, SAM attention layers, and RemoteCLIP vision encoders), not 4 ms.
- **Mathematical Relationship:** Binary IoU is strictly related to F1 score by $IoU = \frac{TP}{TP + FP + FN} = \frac{F1}{2 - F1}$.
- **RemoteCLIP Filtering Effect:** Negative prompt aerial reranking filters out false alarm background clutter. This suppresses false positives ($FP \downarrow$), increasing **Precision**, while preserving genuine infrastructure recall.
