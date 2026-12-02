FROM python:3.15-slim

RUN pip install --no-cache-dir torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu
COPY requirements.txt /
RUN pip install --no-cache-dir -r /requirements.txt

RUN useradd --create-home ner
USER ner
WORKDIR /home/ner
# The model is part of the image: the service needs no Internet.
COPY server.py ./
RUN python -c "import server; server.load_model()"
ENV HF_HUB_OFFLINE=1

EXPOSE 8000
HEALTHCHECK --start-period=2m CMD python -c "import urllib.request as r; r.urlopen('http://localhost:8000/health')"
CMD ["gunicorn", "--bind=0.0.0.0:8000", "--workers=1", "--threads=4", "--control-socket=/tmp/gunicorn.sock", "--timeout=300", "server:create_app()"]
