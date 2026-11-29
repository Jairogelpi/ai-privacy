This module extends `ai_privacy_guard` with a named entity recognition model, which finds the personal data that lists and rules cannot: unusual names, addresses, health conditions, passwords...

The model runs in a service you host, so that no text leaves your network to be analyzed. If the service fails, nothing is sent by default.

Any service with the API of [Presidio Analyzer](https://microsoft.github.io/presidio/) can be used, provided it accepts a list of texts. The repository includes one based on [GLiNER](https://github.com/urchade/GLiNER) in `ner_service`.
