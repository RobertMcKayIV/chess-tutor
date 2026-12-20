FROM python:3.13-slim

# Stockfish does the chess analysis; the app runs it as a separate program.
RUN apt-get update \
    && apt-get install -y --no-install-recommends stockfish \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir ".[llm]"

ENV STOCKFISH_PATH=/usr/games/stockfish \
    TUTORLOOP_DB=/data/tutorloop.db \
    TUTORLOOP_WORKERS=1

EXPOSE 8080
CMD ["tutorloop", "serve", "--host", "0.0.0.0", "--port", "8080"]
