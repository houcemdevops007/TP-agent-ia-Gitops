# Une image, deux programmes : l'agent (par défaut) et le serveur MCP (voir manifests/03-mcp.yaml)
FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY mcp_serveur ./mcp_serveur
COPY runbooks ./runbooks
RUN mkdir /data && chown 65534 /data
USER 65534
ENV HOME=/tmp
EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
