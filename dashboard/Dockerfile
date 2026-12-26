FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    API_BASE_URL=http://localhost:8000

WORKDIR /app

RUN addgroup --gid 1001 --system app && adduser --uid 1001 --gid 1001 --system --home /tmp --no-create-home app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY __init__.py app.py constants.py api_client.py auth.py theme.py components.py ./
COPY .streamlit/config.toml /app/.streamlit/config.toml
RUN chown -R root:app /app && chmod -R a+rX /app

USER 1001:1001

EXPOSE 8501

HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health')"]

CMD ["streamlit", "run", "app.py", "--server.port=8501", "--server.address=0.0.0.0", "--server.headless=true", "--browser.gatherUsageStats=false"]
