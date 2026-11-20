# Сервис в контейнере: та же версия Python, что и на машине (3.11), плюс py-spy
# для профиля под нагрузкой (на macOS py-spy требует прав root, в контейнере
# достаточно SYS_PTRACE).
FROM python:3.11.14-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt py-spy==0.4.1
COPY app app
COPY scripts scripts
COPY db db
COPY tests tests
COPY pytest.ini .
ENV PYTHONUNBUFFERED=1
CMD exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${WORKERS:-1}
