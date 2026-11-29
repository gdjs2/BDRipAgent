FROM node:22-bookworm-slim AS build
WORKDIR /app
# PT-Gen-Refactor 2.0.0: pin source and verify the archive before building.
ADD --checksum=sha256:52b754f6575703d45f65e4176d4992def02eaf7a35507e28e9f08efda4d2f5c1 https://codeload.github.com/rabbitwit/PT-Gen-Refactor/tar.gz/e7bab2b59a780e41b8f94be8d6401994ea03bdf0 /tmp/upstream.tar.gz
RUN tar -xzf /tmp/upstream.tar.gz --strip-components=1 -C /app && rm /tmp/upstream.tar.gz
# Lock the backend-only build; the separate upstream frontend is not needed.
COPY ptgen/package*.json ./
COPY ptgen/node.ts ./src/node.ts
COPY ptgen/poster-gallery.mjs ./src/poster-gallery.mjs
RUN npm ci --no-audit --no-fund && npm run build && npm prune --omit=dev --no-audit --no-fund

FROM node:22-bookworm-slim
LABEL org.opencontainers.image.source="https://github.com/rabbitwit/PT-Gen-Refactor" \
      org.opencontainers.image.revision="e7bab2b59a780e41b8f94be8d6401994ea03bdf0" \
      org.opencontainers.image.licenses="MIT"
WORKDIR /app
COPY --from=build /app/dist ./dist
COPY --from=build /app/node_modules ./node_modules
COPY --from=build /app/package.json /app/LICENSE ./
ARG APP_UID=1000
ARG APP_GID=1000
RUN test "$APP_UID" -gt 0 && test "$APP_GID" -gt 0 && \
    groupadd --non-unique --gid "$APP_GID" app && \
    useradd --non-unique --uid "$APP_UID" --gid "$APP_GID" --create-home app && \
    mkdir /cache /session && chown "$APP_UID:$APP_GID" /cache /session
ENV NODE_ENV=production PORT=3000 CACHE_DIR=/cache
USER app
CMD ["node", "dist/node.js"]
