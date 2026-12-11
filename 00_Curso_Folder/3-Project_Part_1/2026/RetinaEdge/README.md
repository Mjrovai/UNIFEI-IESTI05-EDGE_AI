> **IESTI05 – Edge AI Engineering (UNIFEI), 2026.2 · Projeto Final, Parte 1**
>
> - **Autora:** Mirela Vitória Domiciano (projeto individual)
> - **Professor:** Marcelo José Rovai
> - **Vídeos:** [apresentação](https://youtu.be/kmjm3rDVYBM) · [demonstração](https://youtu.be/r7unAe7odSk)
> - **Relatório:** [Report/RetinaEdge_Report.pdf](Report/RetinaEdge_Report.pdf) · [slides](Report/RetinaEdge_Slides.pdf)
> - **Repositório original:** https://github.com/MirelaDomiciano/retinaedge
> - **Código:** pasta [Code/](Code/). Os comandos e caminhos abaixo são relativos a ela. Os modelos `.tflite` e as imagens APTOS não estão incluídos, como no repositório da autora.

---

# RetinaEdge

**Diabetic retinopathy grading on a Raspberry Pi 5, fully offline.**

A fundus photograph is graded on the ICDR scale (0 No DR · 1 Mild · 2 Moderate · 3 Severe ·
4 Proliferative DR) and flagged as **referable** (grade ≥ 2) by a quantized CNN running locally
with LiteRT. A Flask web app shows the live camera feed, the grade, the referral decision and the
device metrics.

Final project of Part 1 of **IESTI05 – Edge AI Engineering** (UNIFEI, Prof. Marcelo José Rovai),
and the first step of an undergraduate thesis on cross-domain validation of DR screening at the edge.

> ⚠️ Research prototype. Not a medical device and not validated for clinical use.

## Highlights

- **QWK 0.894 and referable AUC 0.974 on the test set** with a 4.5 MB MobileNetV2 (float16),
  practically the same as a ResNet-50 ten times larger.
- **Input resolution mattered more than architecture:** going from 224 to 384 px closed the gap
  between MobileNetV2 and ResNet-50.
- **INT8 can keep the AUC and still hurt screening:** full INT8 shifts the probabilities, so the
  referral cut-off calibrated on the float model loses sensitivity (0.93 → 0.84).
- **185 duplicate images removed before the split**, including 42 pairs of the same retina with
  different grades in the original labels.

## How it works

```mermaid
flowchart LR
    subgraph Colab["Training (Google Colab)"]
        A[APTOS 2019] --> B[Dedup + split] --> C[Keras training] --> D[TFLite + quantization]
    end
    D --> P[Deploy package<br/>.tflite · config.json · preprocess.py]
    subgraph Pi["Raspberry Pi 5"]
        I1[Camera thread] --> E[preprocess.py<br/>crop · pad · 384 px]
        I2[Upload] --> E
        I3[Test samples] --> E
        E --> F{Checks<br/>retina · brightness}
        F -- ok --> G[LiteRT interpreter<br/>uint8 input]
        F -- fail --> W[Warning]
        G --> H[Thresholds<br/>grade · referable]
        H --> K[Flask UI + API]
        W --> K
    end
    P --> G
```

The same `preprocess.py` runs in Colab and on the Pi, and the decision rules (grading thresholds
and referral cut-off) are fitted on validation and shipped in `config.json`, so the Pi reproduces
the evaluated pipeline exactly.

## Data

[APTOS 2019 Blindness Detection](https://www.kaggle.com/competitions/aptos2019-blindness-detection)
(3,662 images). Images are **not** included in this repository; download them from Kaggle.

The dataset contains the same retina more than once. Duplicates were found with MD5 + perceptual
hashing on the cropped retina:

| Pair type | Pairs | Images removed |
|---|---|---|
| Same grade | 118 | 108 (one copy kept) |
| Different grades | 42 | 77 (both removed) |
| **Total** | **160** | **185** |

Seven of the conflicting pairs disagree on the referral decision itself. The remaining 3,477 images
were split 70 / 15 / 15, stratified by grade.

| | Duplicates, same grade | Duplicates, different grades |
|---|---|---|
| | <img src="Code/evidence/dataset/duplicate_pairs.png" width="320"> | <img src="Code/evidence/dataset/conflicting_pairs.png" width="320"> |

<img src="Code/evidence/dataset/class_distribution.png" width="640">

## Results (held-out test set)

Keras models (thresholds and referral cut-off fitted on validation):

| Model | Input | QWK (argmax) | QWK (thresholds) | Accuracy | AUC referable | Sensitivity | Specificity |
|---|---|---|---|---|---|---|---|
| ResNet-50 | 384 px | 0.887 | 0.901 | 0.791 | 0.979 | 0.946 | 0.915 |
| MobileNetV2 | 384 px | 0.869 | 0.895 | 0.795 | 0.974 | 0.926 | 0.928 |
| ResNet-50 | 224 px | 0.866 | 0.900 | 0.791 | 0.974 | 0.926 | 0.925 |
| MobileNetV2 | 224 px | 0.835 | 0.864 | 0.701 | 0.967 | 0.911 | 0.900 |

TFLite variants deployed on the Pi (384 px, chosen on validation, evaluated once on test):

| Model | Variant | Size | QWK (thresholds) | Accuracy (argmax) | AUC | Sensitivity | Specificity |
|---|---|---|---|---|---|---|---|
| MobileNetV2 | float16 | 4.5 MB | 0.894 | 0.812 | 0.974 | 0.926 | 0.928 |
| MobileNetV2 | full INT8 | 2.7 MB | 0.866 | 0.803 | 0.971 | 0.837 | 0.944 |
| ResNet-50 | dynamic range | 23.9 MB | 0.897 | 0.818 | 0.978 | 0.951 | 0.912 |

<img src="Code/evidence/quantization/qwk_per_variant.png" width="720">

The ROC curves show the INT8 effect: the curve barely moves, but the operating point fitted on the
float model slides down to lower sensitivity.

<img src="Code/evidence/quantization/roc_referable_quantized.png" width="720">

Full ResNet-50 INT8 dropped validation QWK from 0.88 to 0.71; dynamic-range quantization (weights
only) was lossless, which places the problem in the activations.

### On the Raspberry Pi 5

50 inferences per model on the bundled samples, CPU only (4 threads):

| Model | Size (MB) | Inference (ms) | p95 (ms) | End-to-end (ms) | End-to-end FPS | CPU (%) | Model RAM (MB) | Temp (°C) |
|---|---|---|---|---|---|---|---|---|
| MobileNetV2 float16 | 4.5 | 33.7 | 34.0 | 45.7 | 21.9 | 79.6 | 7.9 | 59.0 |
| MobileNetV2 INT8 | 2.7 | **9.3** | 9.5 | **24.2** | **41.3** | **52.5** | n/a¹ | 57.9 |
| ResNet-50 dynamic | 24.0 | 135.6 | 137.0 | 147.7 | 6.8 | 88.4 | 69.4 | 67.2 |

Pre-processing takes 7.3 ms for every model. INT8 is 3.6× faster than float16 and the ResNet-50 is
4× slower, so the float16 MobileNetV2 is the default: it keeps the accuracy of the ResNet-50 at
more than 20 FPS.

¹ Model RAM is the change in process RSS when the interpreter is loaded; for INT8 it came out
negative (memory released during the load), so it is not a valid measurement.

Full numbers: [`results/benchmark_results.csv`](Code/results/benchmark_results.csv).

Live app on the Pi, re-capturing fundus photographs shown on a monitor:

| Grade 4 sample | Grade 2 sample (low-confidence warning) |
|---|---|
| <img src="Code/evidence/raspi_test/test1.png" width="420"> | <img src="Code/evidence/raspi_test/test2.png" width="420"> |

## Hardware

| Component | Specification |
|---|---|
| Board | Raspberry Pi 5, 8 GB RAM |
| Camera | Raspberry Pi Camera Module (CSI) |
| Cooling | case with active fan |
| Storage | 64 GB microSD |
| Power | 5 V / 5 A USB-C |
| Capture target | monitor showing fundus photographs |

The camera mode re-captures fundus photographs shown on a monitor, a simulation of a fundus camera.

## Quick start

```bash
sudo apt install -y python3-picamera2 python3-venv
git clone <repo-url> && cd retinaedge/app
unzip -n retinaedge_384.zip          # config.json, models/, samples/ (deploy package)
python3 -m venv --system-site-packages .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m pytest -q tests            # 37 unit tests
python app.py                        # http://<pi-ip>:5000
```

| Command | What it does |
|---|---|
| `python app.py` | web app with live camera, upload and test samples |
| `python app.py --model resnet50_384_dynamic` | start with another model (it can also be switched in the page) |
| `python app.py --no-camera` | upload and samples only |
| `python app.py --benchmark --runs 5` | latency, FPS, CPU, RAM and temperature for every model |

The app reports a clear message instead of a grade when no retina is found or the image is too dark,
and flags low-confidence predictions. Details and API routes: [`app/README.md`](Code/app/README.md).

## Repository

```
app/        Raspberry Pi application: Flask, camera, LiteRT inference, benchmark, unit tests
training/   Colab notebook and dataset scripts
evidence/   figures and CSVs behind the report: dataset/, training/, evaluation/, quantization/, raspi_test/
results/    Raspberry Pi benchmark (benchmark_results.csv / .json)
docs/       Technical report (PDF)
```

Models (`.tflite`) and APTOS images are kept out of Git; the deploy package is generated by the
`Deploy Package` cell of the training notebook.

## Limitations

- Single source domain (APTOS). Performance on other cameras and populations is the subject of the
  thesis (Messidor-2, domain adaptation).
- Screen re-capture adds glare, moiré and colour loss compared with a real fundus camera.
- The referral cut-off of the INT8 model was not recalibrated.

## License

Code released under the [MIT License](Code/LICENSE). The APTOS 2019 images are not part of this
repository and remain subject to the [Kaggle competition rules](https://www.kaggle.com/competitions/aptos2019-blindness-detection/rules).

## Author

Mirela Vitória Domiciano, Computer Engineering, UNIFEI.