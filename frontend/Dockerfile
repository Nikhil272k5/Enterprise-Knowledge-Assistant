# syntax=docker/dockerfile:1
# Build stage: Red Hat UBI Node.js; runtime stage: Red Hat UBI nginx. Both run as non-root (UID 1001).
FROM registry.access.redhat.com/ubi9/nodejs-22-minimal:latest AS build
WORKDIR /opt/app-root/src
COPY --chown=1001:0 package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY --chown=1001:0 . .
RUN npm run build

FROM registry.access.redhat.com/ubi9/nginx-126:latest
USER 0
COPY --from=build /opt/app-root/src/dist /opt/app-root/src
COPY nginx.conf /etc/nginx/nginx.conf
RUN chown -R 1001:0 /opt/app-root/src /etc/nginx /var/log/nginx /run \
 && chmod -R g=u /opt/app-root/src /etc/nginx /var/log/nginx /run
USER 1001
EXPOSE 8080
CMD ["nginx", "-g", "daemon off;"]