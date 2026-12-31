# Día 17 en la nube (varios despachos y portal de clientes). Necesita un disco persistente montado en /datos.
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app/ app/
COPY --from=web /web/dist web/dist
ENV DIA17_MODO=nube DIA17_DB=/datos/dia17.sqlite3
# La llave maestra va en la variable DIA17_LLAVE_MAESTRA (genérala con: python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())")
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
