# FoodWise

### Make good food go further.

FoodWise is a food-waste tracking and surplus-sharing MVP for kitchens and community organizations. It brings daily kitchen activity, donation listings, and pickup handoffs into one simple workspace—helping teams understand what they prepare, identify safe surplus, and coordinate where it goes.

**Live demo:** [foodwise-pl2y.onrender.com](https://foodwise-pl2y.onrender.com) · **API reference:** [Interactive API docs](https://foodwise-pl2y.onrender.com/docs)

> The hosted demo runs on Render’s free plan with local SQLite storage. It is intended for demonstration; data may not persist if the service is recreated.

## What you can do

- Record food production and waste, including a reason for waste.
- Review inventory and remaining quantities.
- List safe food surplus for donation.
- Let community organizations request listed donations.
- Track a request through pickup and delivery.
- View activity summaries, waste trends, and a simple rolling-average planning hint.

## How it works

The responsive website is served by a FastAPI application. Its JavaScript dashboard calls the app’s REST API; the API reads and writes records using SQLAlchemy and a local SQLite database by default. FastAPI also provides interactive API documentation at `/docs`.

The planning hint loads the included trained demand forecasting model and uses the latest seven production records for the selected food item. A transparent recent-production baseline is shown when there is not enough history. On a fresh demo database, seven days of sample production history are seeded so the forecast is ready to show.

## Technology

| Layer | Technology |
| --- | --- |
| User interface | HTML, CSS, JavaScript |
| API and application server | Python, FastAPI, Uvicorn |
| Database access | SQLAlchemy |
| Default database | SQLite |
| Optional database | MySQL 8 via PyMySQL |
| Container | Docker |
| Hosting | Render |

## Run locally

### Requirements

- Python 3.10 or newer
- Git (if cloning the repository)

### Windows PowerShell

```powershell
git clone https://github.com/gufrxn999/FoodWise-MVP.git
cd FoodWise-MVP\foodwise-backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

### macOS or Linux

```bash
git clone https://github.com/gufrxn999/FoodWise-MVP.git
cd FoodWise-MVP/foodwise-backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) for the landing page and dashboard. Open [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) to explore the API. Stop the local server with `Ctrl+C`.

On first start, the app creates its database tables and seeds demo organizations and food items. The default SQLite file is created in the backend directory.

## API overview

All endpoints below are available under `/api` unless shown otherwise.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET`, `POST` | `/organizations` | List and create organizations |
| `GET`, `POST` | `/food-items` | List and create food items |
| `POST` | `/production-records` | Record production |
| `POST` | `/waste-records` | Record waste |
| `GET` | `/inventory` | Summarize quantities by food item |
| `GET`, `POST` | `/donations` | List available surplus and create listings |
| `GET`, `POST` | `/donation-requests` | View requests and request a donation |
| `PATCH` | `/deliveries/{request_id}` | Update pickup or delivery status |
| `GET` | `/analytics/summary` | Read dashboard summary metrics |
| `GET` | `/analytics/waste-trend` | Read waste history |
| `GET` | `/predictions/waste` | Get the baseline planning estimate |
| `GET` | `/health` | Check service health |

The API supports creating, reading, and updating the workflows above. Delete endpoints are not currently part of this MVP.

## Database configuration

SQLite is used automatically for local development. To use MySQL, set `DATABASE_URL` in `foodwise-backend/.env`, for example:

```env
DATABASE_URL=mysql+pymysql://USER:PASSWORD@HOST:3306/DATABASE
```

Keep credentials private and do not commit `.env` files.

## Deployment

The repository includes a Render Blueprint (`render.yaml`) and a Dockerfile in `foodwise-backend/`. To deploy, create a new Blueprint in Render and connect this GitHub repository. Render builds the container and provides a public URL; the landing page, dashboard, health endpoint, and API docs are served by the same app.

For deployments that need durable data, configure a managed database and point `DATABASE_URL` to it. The included free-plan SQLite setup is suitable for demos, not dependable long-term storage.

## Project status

FoodWise is a working MVP and demonstration project. It includes an operational dashboard and API workflows, but it is not a production food-safety certification system. Donors remain responsible for confirming food is safe and suitable before listing it.

