FROM python:3.12-slim-bookworm
WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/playwright \
    CHROME_CHANNEL=chromium
COPY requirements.txt .
ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
RUN python -m pip install --timeout 60 --no-cache-dir -r requirements.txt
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && python -m playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*
COPY app.py bilibili_share.py douyin_player.py media_limits.py quota.py redbook_share.py ./
RUN useradd --create-home appuser
USER appuser
EXPOSE 8787
CMD ["python", "app.py", "--host", "0.0.0.0", "--port", "8787"]
