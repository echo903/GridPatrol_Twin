FROM python:3.11-slim
WORKDIR /checks
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY platform.schema.json verify.py protocol_checks.py ./
COPY examples/ examples/
USER 65534:65534
CMD ["python", "-B", "verify.py"]
