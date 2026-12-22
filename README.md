# Consolidation Settlement with OpenSeesPy

Consolidation settlement of clay under footings, comparing finite element results with the classical formulas.

- `asentamiento_consolidacion.ipynb`: three stress paths (Cc, Cs, and Cs then Cc)
- `consolidacion_opensees_ocr_bounding_cam_clay.ipynb`: 2D coupled analysis with BoundingCamClay, OCR and pore pressure
- `dashboard/`: Streamlit dashboard with settlements at 1, 5, 10 and 20 years for a set of footings

## Run the dashboard

```powershell
pip install -r dashboard/requirements.txt
```

```powershell
streamlit run dashboard/app.py
```

The content is in Spanish.
