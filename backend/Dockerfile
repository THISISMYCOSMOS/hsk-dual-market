FROM python:3.12-slim
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt && useradd --uid 10001 --create-home hsk && mkdir /private-data && chown hsk /private-data
COPY backend/app backend/app
COPY config/network config/network
COPY shared shared
USER 10001
ENV PYTHONDONTWRITEBYTECODE=1
CMD ["uvicorn","backend.app.institutional.service:create_app","--factory","--no-access-log","--host","0.0.0.0","--port","8770"]
