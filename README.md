# FoodWise

FoodWise is an AI-assisted food surplus and redistribution system for food businesses and NGOs. It now includes the working MVP described in the project deck: a FastAPI REST API, SQLAlchemy persistence, a responsive dashboard, analytics, donation workflow primitives, and a rolling-average waste forecast that can later be replaced with a trained scikit-learn model.

## Run locally

On macOS/Linux, extract the ZIP, open a terminal in `foodwise-backend`, and run `sh start.sh`. The launcher creates a virtual environment, installs dependencies, and starts the app. Then open [http://127.0.0.1:8000/](http://127.0.0.1:8000/) for the FoodWise landing page. Choose **Open dashboard** to reach the operations workspace; the API docs are at `/docs`. Keep the terminal window open while using the app; press `Ctrl+C` to stop it.

Alternatively, start it manually:

```bash
cd foodwise-backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

The default configuration uses a local SQLite database and seeds a donor, an NGO, and three food items on first start. For MySQL 8, set `DATABASE_URL=mysql://...` (and the `DB_*` settings if needed) in `foodwise-backend/.env`.

## Implemented API surface

- `POST /api/production-records` records production and calculates the safe-until time.
- `GET /api/inventory` summarizes produced, wasted, and remaining quantities.
- `POST /api/waste-records` records waste with a reason.
- `GET|POST /api/donations` lists surplus and creates donation listings.
- `POST /api/donation-requests` lets an NGO request available surplus.
- `PATCH /api/deliveries/{request_id}` moves a request through pickup/delivery states.
- `GET /api/analytics/summary`, `/api/analytics/waste-trend`, and `/api/predictions/waste` power the dashboard.

The forecast intentionally starts with a transparent rolling-average baseline. Historical data can be used to add the planned time-based scikit-learn training pipeline without changing the frontend contract.

## Public deployment

The repository includes a Render Blueprint and Dockerfile. Push the project to GitHub, create a new Blueprint in Render, and select this repository. Render will build the service and provide a public `*.onrender.com` URL; the dashboard opens at that URL and the API docs remain at `/docs`. The included free plan uses local SQLite storage, which is suitable for a demo but may reset when the service is recreated. For durable production data, configure a managed MySQL database and set the matching `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, and `DB_PASSWORD` environment variables.
