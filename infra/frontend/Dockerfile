FROM node:22.15.0-alpine AS build
WORKDIR /app
COPY app/package.json app/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY app/ ./
RUN npm run build
FROM nginxinc/nginx-unprivileged:1.27.5-alpine
COPY --chmod=0644 infra/frontend/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build --chmod=755 /app/dist /usr/share/nginx/html
EXPOSE 8080
