FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt ./
COPY src/ ./src/
COPY plugin.toml ./
COPY dependencies/governancekit/pyproject.toml dependencies/governancekit/README.md dependencies/governancekit/LICENSE ./dependencies/governancekit/
COPY dependencies/governancekit/src/ ./dependencies/governancekit/src/
COPY dependencies/governancekit/scenarios/ ./dependencies/governancekit/scenarios/

RUN pip install --no-cache-dir -r requirements.txt

ENTRYPOINT ["python", "src/main.py"]
