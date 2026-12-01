# Pretrained ML/DL models for OpenFOAM post-processing — an honest survey

*Last reviewed: 2026-11-29. This page exists so the Predict page does not over-promise.*

The short version: **there is no pretrained model anywhere that automates the
post-processing of an arbitrary OpenFOAM v14 case.** Everything that exists is
either (a) a surrogate for a narrow physics class, (b) a research artifact with
no stable inference path, or (c) an LLM for case setup, not post-processing.
This is why the built-in Predict page trains models **on your own runs** — it is
the only "pretrained" that is guaranteed relevant to your cases.

## What was evaluated

| Project | What it actually is | Why it is not bundled |
|---|---|---|
| **NVIDIA PhysicsNeMo-CFD + DoMINO** ([physicsnemo-cfd](https://github.com/NVIDIA/physicsnemo-cfd), checkpoint `nvidia/domino_drivaerml/domino_drivaerml_surface_checkpoint` on Hugging Face) | Automotive external-aero surface pressure/wall-shear predictor (~millions of cells handled via graph/voxel operators). Hydra/NIM workflow. | Not a general OpenFOAM post-processor: automotive external aerodynamics only; needs GPU + `physicsnemo` + a NIM/NGC-style inference path; `.mdlus` checkpoints are multi-GB. Offered as *optional, clearly-labelled download only*; never a dependency. |
| **AeroZoo / PhysicsNeMo Aerodynamics** ([HF dataset](https://huggingface.co/datasets/nvidia/AeroZoo)) | 3,816 OpenFOAM-14 RANS cases (transition-SST) released as training data (DomainMesh format, needs physicsnemo ≥ 2.1.0). | A **dataset**, not an inference tool. Useful only if you want to train your own surrogate with NVIDIA's stack — outside this app's scope. |
| **The Well** ([polymathic-ai/FNO-active_matter](https://huggingface.co/polymathic-ai/FNO-active_matter)) | FNO benchmark checkpoints for general PDE families (MHD, active matter, …). | Research benchmarks, not CFD post-processing of v14 solver logs. No maintained OpenFOAM integration. |
| **DeepCFD** ([HF: vamsigudipati/deepcfd-model](https://huggingface.co/vamsigudipati/deepcfd-model)) | UNet predicting Ux, Uy, p for 2-D **steady laminar** flow around obstacles; trained on the DeepCFD dataset (Zenodo 3666056). | 2-D laminar only; domain-specific; small context. Interesting demo, not general automation. |
| **surrogate-newton-cfd checkpoints** ([HF: xzztj/surrogate-newton-cfd-checkpoints](https://huggingface.co/xzztj/surrogate-newton-cfd-checkpoints)) | FSB-DiT (airfoil 2-D, 90.5 M params) and FSB-HM-FNO (wing 3-D, 2.98 B params / ~22.6 GB). | 3-D model needs custom release code and enormous weights; 2-D model is airfoil-only. Catalogue reference, never bundled. |
| **CFD-copilot / NL2FOAM-style LLM fine-tunes** | Case-setup copilots; no maintained public weights for post-processing. | An LLM for setup is what the **AI Lab** provides via your own key; no weights exist to download. |

## What the app does instead

1. **Learn from your own runs** (Predict page): ridge regression on features
   extracted from your completed solver logs — residuals at the first 5 time
   levels, early max Courant, mesh cells when the logs record them. Targets:
   execution time, number of time levels, final residual of any primary field.
   Requires ≥ 10 usable runs; 20 % holdout reported honestly (R² can be "n/a"
   for constant targets); scikit-learn when available, NumPy ridge otherwise;
   models stored as JSON under `<workspace>/.ml/`.
2. **Dataset export** (Data & Reports page): `dataset-runs.csv` /
   `dataset-series.csv` — exactly the format you would feed to any of the
   projects above if you wanted to train your own surrogate later.
3. **AI Lab**: chat with a one-click local assistant (Quick Connect, Ollama) or
   bring your own key (any major hosted provider)
   for interpreting logs, checkMesh output and residual trends — the closest
   thing to "automated analysis" that works on arbitrary cases today.

## If you still want to try a pretrained surrogate

Start with [AeroZoo](https://huggingface.co/datasets/nvidia/AeroZoo) +
[physicsnemo-cfd](https://github.com/NVIDIA/physicsnemo-cfd) (external aero,
NVIDIA stack) or the [DeepCFD demo](https://huggingface.co/vamsigudipati/deepcfd-model)
(2-D laminar). Treat all of them as experiments: validate against your own
OpenFOAM solutions before trusting a single prediction, and never replace
checkMesh/validation evidence with a surrogate's output.
