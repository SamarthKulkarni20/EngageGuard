# Dashboard add-on instructions

Extract this archive into the root of `C:\Users\user\Desktop\EngageGuard`, preserving folder paths. It adds files and does not replace the existing project.

Add `streamlit==1.66.0` to the existing `requirements.txt` if absent; preserve all existing pins. Then, in the activated `.venv`, run:

```powershell
python -m pip install streamlit==1.66.0
python -m pytest tests/test_dashboard_schema.py -v
python -m pytest -q
python -m streamlit run app.py
```

Open the local URL printed by Streamlit, usually `http://localhost:8501`. Demo records are synthetic. This add-on does not train a model, download DAiSEE, or change the existing pipeline.
