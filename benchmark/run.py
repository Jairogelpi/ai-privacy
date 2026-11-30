"""Sanitize the corpus. Input of ``odoo shell``: see the README."""

import json

with open("/mnt/extra-addons/benchmark/corpus.json", encoding="utf-8") as file:
    corpus = json.load(file)
engine = env["ai.privacy.engine"]  # noqa: F821
partner = env["res.partner"].create({"name": "Zzqx Kkwv"})  # noqa: F821
result = []
for item in corpus:
    session_key = engine.sanitize_records(partner)["session_key"]
    outbound = engine.sanitize_text(item["text"], session_key)
    restored = engine.restore_response(outbound, session_key)
    result.append({"outbound": outbound, "restored": restored})
env.cr.rollback()  # noqa: F821
print("@@" + json.dumps(result) + "@@")
