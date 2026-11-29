FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN mkdir -p /app/data && chmod -R 777 /app/data

EXPOSE 7860

CMD ["uvicorn", "web:app", "--host", "0.0.0.0", "--port", "7860"]
