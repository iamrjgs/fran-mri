FROM python:3.11-slim

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY fran ./fran
COPY static ./static

ENV FRAN_DATA=/data PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["uvicorn", "fran.main:app", "--host", "0.0.0.0", "--port", "8080"]
