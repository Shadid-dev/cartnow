# cartnow
Demo shop for the ThreadLine incident demo.

## Run locally
```bash
pip install -r requirements.txt
flask --app app run --port 5001
```
Then open http://127.0.0.1:5001

To send checkout crashes to a local ThreadLine, set this before starting the shop:
```bash
export THREADLINE_URL=http://127.0.0.1:8000
```