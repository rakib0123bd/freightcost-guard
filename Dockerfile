# FreightCostGuard API + dashboard image.
# NOTE: this Dockerfile has been written but NOT built or run by the authors yet
# (see README "Honest status"). Treat it as a starting point.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FCG_DB=/data/freightcostguard.db

WORKDIR /app
COPY requirements.txt pyproject.toml README.md ./
RUN pip install --no-cache-dir -r requirements.txt
COPY src ./src
COPY app ./app
COPY config ./config
COPY data ./data
RUN pip install --no-cache-dir -e . && mkdir -p /data

EXPOSE 8000 8501
# Default: the FastAPI service. For the dashboard instead, run:
#   docker run -p 8501:8501 <image> streamlit run app/streamlit_app.py --server.address 0.0.0.0
CMD ["uvicorn", "freightcostguard.api:app", "--host", "0.0.0.0", "--port", "8000"]
