FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 8501
# Default: rebuild everything (Stages 2-4) from the submitted 29 Nov 2026 archive.
# Use "python run_pipeline.py --collect" to collect fresh data first (needs internet).
CMD ["python", "run_pipeline.py"]
