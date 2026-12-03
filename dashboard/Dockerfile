FROM nginx:alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY index.html runtime.json /usr/share/nginx/html/
COPY studio /usr/share/nginx/html/studio
COPY assets /usr/share/nginx/html/assets
COPY replays/*.json /usr/share/nginx/html/replays/
