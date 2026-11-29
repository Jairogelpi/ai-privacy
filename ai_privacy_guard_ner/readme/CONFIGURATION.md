1. Start the service: `docker compose -f docker-compose.ner.yml up -d --build`. It needs some 4 GB of memory. The model is downloaded when the image is built; the service itself has no access to the Internet.
2. Go to **AI Privacy → Settings → Entity Recognition** and set its address, e.g. `http://ner:8000`.
3. Choose what to do if the service fails.

The service must only be reachable by Odoo, as it has no authentication.
