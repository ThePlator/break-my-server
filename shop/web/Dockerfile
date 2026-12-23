FROM node:24.24.0-alpine@sha256:deb5d6677935319519001805859a80efb24b45a7e9e291f574809f3b938eba6f AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY tsconfig.json ./
COPY src src
COPY public public
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.29.8-alpine-slim@sha256:59678856b05324b7f6371f26eb1520be7fcd8bdc8ab380fc4913db8503e5a842
COPY nginx.conf /etc/nginx/nginx.conf
COPY --from=build /web/dist /srv
EXPOSE 8080
# Often while starting, then seldom: every check starts a new program, which costs CPU.
HEALTHCHECK --interval=15s --timeout=2s --start-period=30s --start-interval=1s --retries=3 \
  CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/healthz"]
# Skips the image's start scripts, which need to write to the read-only file system.
ENTRYPOINT ["nginx", "-g", "daemon off;"]
CMD []
