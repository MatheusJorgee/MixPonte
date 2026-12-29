FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py .
COPY mixponte mixponte
# o app não roda como administrador; grava em /app e .contas, mas não altera o próprio código em mixponte/
RUN useradd --create-home app && mkdir .contas && chown app /app .contas
USER app
# dentro do contêiner escuta em todas as interfaces; publique só no seu computador: -p 127.0.0.1:8888:8888
ENV MIXPONTE_CONTAINER=1 PYTHONUNBUFFERED=1
EXPOSE 8888
CMD ["python", "app.py"]
