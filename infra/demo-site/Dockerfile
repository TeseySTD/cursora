# syntax=docker/dockerfile:1
# The demo customer site ("Demo shop"): plain static HTML, no build step. Build context: infra/demo-site.
FROM nginx:1.31.7-alpine
COPY site/ /usr/share/nginx/html/
EXPOSE 80
