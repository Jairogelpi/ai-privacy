# Security policy

Only the latest release of the `19.0` branch is supported.

**Report vulnerabilities in private**, with the
[form of GitHub](https://github.com/jairogelpi/ai-privacy/security/advisories/new), and
never with real personal data. Please include a made-up text or record that reproduces it.

These are vulnerabilities:

- A field protected by a policy reaches the outbound payload.
- A token is restored for a user who cannot read the original value.
- A session, or the question of somebody else, can be read.
- A text makes the engine invent, forge or leak tokens, or takes disproportionate time.

A value in free text that the detection misses is a known limit (see the
[benchmark](benchmark)). It can be reported as an ordinary issue, with made-up data.
