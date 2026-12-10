FROM node:22-alpine AS builder

WORKDIR /app/frontend
COPY package.json package-lock.json ./
RUN npm ci

ARG VITE_API_BASE_URL=""
ARG VITE_CESIUM_ION_TOKEN=""
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}
ENV VITE_CESIUM_ION_TOKEN=${VITE_CESIUM_ION_TOKEN}
COPY . .
RUN npm run build

FROM nginx:1.27-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /app/frontend/dist /usr/share/nginx/html

EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
