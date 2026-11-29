FROM node:22-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    chromium xvfb x11vnc novnc websockify fonts-wqy-zenhei \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY douban-browser/package*.json ./
RUN npm ci --omit=dev --no-audit --no-fund
COPY douban-browser/*.mjs ./
ARG APP_UID=1000
ARG APP_GID=1000
RUN groupadd --non-unique --gid "$APP_GID" app && \
    useradd --non-unique --uid "$APP_UID" --gid "$APP_GID" --create-home app && \
    mkdir /profile /session && chown "$APP_UID:$APP_GID" /profile /session
ENV DISPLAY=:99 HOME=/home/app CHROMIUM_PATH=/usr/bin/chromium
USER app
CMD ["node", "server.mjs"]
