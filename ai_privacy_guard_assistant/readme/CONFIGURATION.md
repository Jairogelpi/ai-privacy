Go to **AI Privacy → Settings → Assistant** and set the address, model and key of any provider with the chat API of OpenAI, e.g. OpenAI (`https://api.openai.com/v1`), Mistral (`https://api.mistral.ai/v1`), or your own Ollama (`http://llm:11434/v1`).

To use a local model, start the one of the repository: `docker compose -f docker-compose.llm.yml up -d --build`, and attach Odoo to its network: `docker network connect ai-privacy-llm <odoo container>`.
