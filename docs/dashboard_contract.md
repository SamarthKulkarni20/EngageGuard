# EngageGuard dashboard CSV contract

The dashboard's demo records are synthetic and must not be presented as actual student observations or trained-model outputs.

Required columns:
- `session_id`: session identifier
- `student_id`: pseudonymous learner identifier
- `window_start_sec`: numeric window start in seconds
- `window_end_sec`: numeric window end in seconds
- `engagement_pred`: `Very Low`, `Low`, `High`, or `Very High`

Optional columns:
- `prob_very_low`, `prob_low`, `prob_high`, `prob_very_high`: class probabilities between 0 and 1; if all four are supplied, each row should sum to approximately 1
- `anomaly_score`: upstream anomaly score, not inherently a probability
- `anomaly_flag`: review flag (true/false, 1/0, yes/no)
- `explanation`: explanation supplied by an upstream component

This is an integration proposal; confirm it against Section 1 output before final integration. A review flag is not proof of misconduct.

Run locally:
```powershell
python -m pip install -r requirements.txt
python -m streamlit run app.py
```
