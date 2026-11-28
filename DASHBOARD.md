# Private dashboard on the VPS

1. Add DNS A record trader pointing to this VPS. Do not replace the existing h00k.top records. If using Cloudflare, use DNS-only for initial certificate issuance.
2. Install the trader normally. Check curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8317/ (200 once ledger exists, 503 if not).
3. Use existing Nginx and Certbot. Install apache2-utils for htpasswd; if certbot is not installed install certbot and python3-certbot-nginx. Check port 80/443 reachability. Create a password file: sudo htpasswd -c /etc/nginx/.htpasswd-trader trader; do not reuse h00k credentials.
4. Add a new Nginx HTTP vhost (without proxy until HTTPS exists):
    
    server {
        listen 80;
        server_name trader.h00k.top;
        location / { return 404; }
    }

Save as /etc/nginx/sites-available/trader.h00k.top and symlink into sites-enabled. Run nginx -t && systemctl reload nginx. Obtain certificate with certbot certonly --nginx -d trader.h00k.top. Only continue on success. If a vhost already exists, inspect rather than overwrite.
5. Replace only that vhost with the HTTPS configuration:

    server {
        listen 80;
        server_name trader.h00k.top;
        return 301 https://$host$request_uri;
    }
    server {
        listen 443 ssl;
        server_name trader.h00k.top;
        ssl_certificate /etc/letsencrypt/live/trader.h00k.top/fullchain.pem;
        ssl_certificate_key /etc/letsencrypt/live/trader.h00k.top/privkey.pem;
        ssl_protocols TLSv1.2 TLSv1.3;
        auth_basic "Private Scalper";
        auth_basic_user_file /etc/nginx/.htpasswd-trader;
        location / {
            proxy_pass http://127.0.0.1:8317;
            proxy_set_header Host $host;
            proxy_set_header Authorization "";
            proxy_read_timeout 10s;
        }
    }

Run nginx -t && systemctl reload nginx. Visit https://trader.h00k.top and authenticate. No public HTTP access to trading data; port 8317 remains loopback-only. Confirm renewal with certbot renew --dry-run when convenient.
