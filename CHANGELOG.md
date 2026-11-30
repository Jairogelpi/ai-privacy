# Changelog

Versions are those of `ai_privacy_guard`.

## [19.0.1.5.0] - 2026-11-30

### Added

- Detection of plates, social security numbers, passports, IP addresses, old dates,
  credentials and health data, and of VAT numbers with dots.
- A name that is detected once is found everywhere, even in part.
- Card views for mobile devices.
- Benchmark of the detection.

### Fixed

- An IBAN or a card next to other words or numbers could go unnoticed.
- Surnames left out by the model were sent.
- The labels of the Live Preview were not translated.

### Changed

- `ai_privacy_guard_ner` 19.0.1.1.0: the default minimum score is 0.2. Installations that
  saved another one keep it.

## [19.0.1.4.1] - 2026-11-29

### Added

- `ai_privacy_guard_ner`: entity recognition with a self-hosted model.
- `ai_privacy_guard_assistant`: ask an AI about a record and read the decoded answer.

### Fixed

- Details of the interface.
