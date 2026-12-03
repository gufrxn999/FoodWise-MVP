FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY foodwise_model.py ./foodwise_model.py
COPY model ./model
COPY foodwise_synthetic_data.csv ./synthetic_data.csv
RUN python foodwise_model.py train --data synthetic_data.csv --model-path model/foodwise_model.joblib
COPY frontend ./frontend

EXPOSE 8000
CMD ["sh", "-c", "python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]

