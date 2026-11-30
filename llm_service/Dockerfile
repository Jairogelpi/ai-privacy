FROM ollama/ollama:0.40.19
ARG MODEL=qwen2.5:3b
# Loading the model takes longer than any reasonable timeout: never unload it.
ENV OLLAMA_MODELS=/models OLLAMA_KEEP_ALIVE=-1
RUN useradd --create-home llm && mkdir /models && chown llm /models
USER llm
WORKDIR /home/llm
# The model is part of the image: the service needs no Internet.
RUN ollama serve & sleep 5 && ollama pull ${MODEL}
HEALTHCHECK --start-period=1m CMD ["ollama", "list"]
