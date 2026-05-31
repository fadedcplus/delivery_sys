FROM python:3.13-slim

WORKDIR /app

# Устанавливаем зависимости
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Копируем проект
COPY . .

# Создаём папки для данных и моделей
RUN mkdir -p data models_saved

EXPOSE 8000

CMD ["python", "run.py"]
