FROM python:3.12-slim
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY sao ./sao
COPY web ./web
COPY agents.yaml ./agents.yaml

ENV SAO_DB=/data/sao_board.db \
    SAO_MANIFEST=/app/agents.yaml \
    SAO_WEB_DIR=/app/web \
    PYTHONUNBUFFERED=1

RUN mkdir -p /data
VOLUME ["/data"]
EXPOSE 8848

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8848/api/health').read()"

CMD ["python","-m","uvicorn","sao.server:app","--host","0.0.0.0","--port","8848"]
