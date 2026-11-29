FROM ollama/ollama:latest
ARG MODEL=qwen2.5:3b
# The model is part of the image: the service needs no Internet.
RUN ollama serve & sleep 5 && ollama pull ${MODEL}
