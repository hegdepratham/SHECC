FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    g++ \
    stockfish \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY engine/ /app/engine/
RUN g++ -std=c++20 -O3 -Wall -Wextra -Iengine/src engine/src/*.cpp -o /app/chess_clone

COPY server/requirements.txt /app/server/requirements.txt
RUN pip install --no-cache-dir -r /app/server/requirements.txt

COPY tools/ /app/tools/
COPY data/style_profile.json /app/data/style_profile.json
COPY data/opening_book.tsv /app/data/opening_book.tsv
COPY data/mistake_puzzles.json /app/data/mistake_puzzles.json
COPY reports/phase4_context.json /app/reports/phase4_context.json
COPY server/ /app/server/

RUN mkdir -p /app/server/uploads && chmod -R 775 /app/server/uploads

ENV SHECC_ANALYSIS_ENGINE_BIN=/usr/games/stockfish
ENV PORT=7860

EXPOSE 7860
CMD ["sh", "-c", "uvicorn server.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
