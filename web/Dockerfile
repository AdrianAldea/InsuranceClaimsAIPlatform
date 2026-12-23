# The handler screen. Node is only needed to build it; the image that runs is nginx.
FROM node:22-alpine AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM nginx:1.29-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /web/dist /usr/share/nginx/html
# Run as the image's normal user, not root: it may write only its cache and its process id.
RUN chown -R nginx:nginx /var/cache/nginx /run
USER nginx
EXPOSE 8080
