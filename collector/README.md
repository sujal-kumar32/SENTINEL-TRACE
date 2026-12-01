# Sentinel Trace Collector

The collector is a lightweight authorised Windows 10/11 telemetry sender.

## Register and start

```powershell
py -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
pip install -r collector\\requirements.txt
python collector\\main.py --backend http://127.0.0.1:8000 --code "ENROLMENT-CODE" --start
```

On Windows, credentials are protected with DPAPI. The collector stores no plaintext device credential.

Stop with `Ctrl+C`. Heartbeats and queued live events remain available for later retransmission.
