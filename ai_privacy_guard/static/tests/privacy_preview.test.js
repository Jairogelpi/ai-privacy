import { expect, test } from "@odoo/hoot";
import { click, edit, queryOne } from "@odoo/hoot-dom";
import { animationFrame } from "@odoo/hoot-mock";
import { PrivacyPreview } from "@ai_privacy_guard/components/privacy_preview/privacy_preview";
import {
    contains,
    defineModels,
    fields,
    models,
    mountWithCleanup,
    onRpc,
} from "@web/../tests/web_test_helpers";

class Partner extends models.Model {
    _name = "res.partner";

    name = fields.Char();

    _records = [
        { id: 1, name: "Alice" },
        { id: 2, name: "Bob" },
    ];
}

defineModels([Partner]);

const PROPS = { action: { context: { default_model: "res.partner" } }, actionId: 1 };

function previewData(name) {
    const row = { id: 1, name: "[PARTNER_01]", comment: "[PARTNER_01_B]" };
    const field = { type: "char", present: true };
    return {
        model: "res.partner",
        model_label: "Contact",
        record_name: name,
        session_key: "secret",
        payload: row,
        fields: [
            {
                ...field,
                name: "name",
                label: "Name",
                raw: name,
                sanitized: "[PARTNER_01]",
                action: "pseudonymize",
            },
            {
                ...field,
                name: "street",
                label: "Street",
                raw: "Elm",
                sanitized: false,
                present: false,
                action: "block",
            },
            { ...field, name: "ref", label: "Ref", raw: "R1", sanitized: "R1", action: false },
        ],
    };
}

onRpc("ai.privacy.engine", "get_preview_models", () => [
    { model: "res.partner", name: "Contact" },
]);

async function selectRecord(name) {
    await contains(".o_record_selector input").click();
    await contains(`.o-autocomplete--dropdown-item:contains(${name})`).click();
    await animationFrame();
}

test("warns when there are no policies", async () => {
    onRpc("ai.privacy.engine", "get_preview_models", () => []);
    await mountWithCleanup(PrivacyPreview, { props: PROPS });
    expect(".alert-warning").toHaveCount(1);
    expect(".o_record_selector").toHaveCount(0);
});

test("shows affected fields, and all of them on demand", async () => {
    onRpc("ai.privacy.engine", "get_preview_data", ({ args }) => {
        expect.step(args);
        return previewData("Alice");
    });
    await mountWithCleanup(PrivacyPreview, { props: PROPS });
    await selectRecord("Alice");
    expect.verifySteps([["res.partner", 1]]);
    expect(".o_aipg_split .card:first-child tbody tr").toHaveCount(2);
    expect(".o_aipg_blocked").toHaveText("not sent");
    await click("#aipg_only_affected");
    await animationFrame();
    expect(".o_aipg_split .card:first-child tbody tr").toHaveCount(3);
});

test("restores a reply with every token of the payload", async () => {
    onRpc("ai.privacy.engine", "get_preview_data", () => previewData("Alice"));
    onRpc("ai.privacy.engine", "restore_response", ({ args, kwargs }) => {
        expect.step([args[1], kwargs.context_source]);
        return "<b>Alice</b>";
    });
    await mountWithCleanup(PrivacyPreview, { props: PROPS });
    await selectRecord("Alice");
    expect(queryOne("#aipg_reply_box").value).toInclude("[PARTNER_01], [PARTNER_01_B]");
    await click("#aipg_reply_box");
    await edit("Hello [PARTNER_01]");
    await click(".btn-primary");
    await animationFrame();
    expect.verifySteps([["secret", "manual_preview"]]);
    // Restored data is text, never markup.
    expect(".o_aipg_restored_box").toHaveText("Restored output for Odoo user\n<b>Alice</b>");
    expect(".o_aipg_restored_box b").toHaveCount(0);
});

test("ignores the answer for a record no longer selected", async () => {
    const { promise: slow, resolve: resolveSlow } = Promise.withResolvers();
    onRpc("ai.privacy.engine", "get_preview_data", async ({ args }) => {
        if (args[1] === 1) {
            await slow;
            return previewData("Alice");
        }
        return previewData("Bob");
    });
    await mountWithCleanup(PrivacyPreview, { props: PROPS });
    await selectRecord("Alice");
    await contains(".o_record_selector input").edit("Bob", { confirm: false });
    await contains(".o-autocomplete--dropdown-item:contains(Bob)").click();
    await animationFrame();
    resolveSlow();
    await animationFrame();
    expect(".o_aipg_split .card-header:first").toHaveText("Odoo (real data) — Bob");
});
