FROM node:22-slim AS build
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM nginx:1.28-alpine
COPY --from=build /app/frontend/dist/ /usr/share/nginx/html/
COPY scripts/integration/nginx.conf /etc/nginx/conf.d/default.conf
