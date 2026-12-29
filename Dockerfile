FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py .
COPY mixponte mixponte
# o app não roda como administrador. Ele cria arquivos em /app, e o bit "sticky" (1775) o impede de
# apagar ou renomear o código, que continua sendo do root
RUN useradd --create-home app && mkdir .contas && chown app .contas && chgrp app /app && chmod 1775 /app
USER app
# dentro do contêiner escuta em todas as interfaces; publique só no seu computador: -p 127.0.0.1:8888:8888
ENV MIXPONTE_CONTAINER=1 PYTHONUNBUFFERED=1
EXPOSE 8888
CMD ["python", "app.py"]
