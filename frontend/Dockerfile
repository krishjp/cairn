# The website for production: built with Expo, served by Caddy
FROM node:22-slim AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
# No EXPO_PUBLIC_API_URL: the website calls the address it was loaded from
RUN npx expo export -p web --output-dir /site

FROM caddy:2.11-alpine
COPY Caddyfile /etc/caddy/Caddyfile
COPY --from=build /site /srv
USER 1000
EXPOSE 8080
