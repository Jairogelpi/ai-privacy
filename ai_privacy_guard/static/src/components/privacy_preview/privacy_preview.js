import { Component, onWillStart, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { RecordSelector } from "@web/core/record_selectors/record_selector";
import { KeepLast } from "@web/core/utils/concurrency";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

const ACTION_META = {
    block: { label: _t("Blocked"), cls: "text-bg-danger" },
    redact: { label: _t("Redacted"), cls: "text-bg-warning" },
    pseudonymize: { label: _t("Pseudonymized"), cls: "text-bg-primary" },
    scale: { label: _t("Scaled"), cls: "text-bg-info" },
    generalize: { label: _t("Generalized"), cls: "text-bg-success" },
    free_text: { label: _t("Free-text scrub"), cls: "text-bg-secondary" },
};

export class PrivacyPreview extends Component {
    static template = "ai_privacy_guard.PrivacyPreview";
    static components = { RecordSelector };
    static props = {
        action: { type: Object, optional: true },
        actionId: { type: [Number, Boolean], optional: true },
        "*": true,
    };

    setup() {
        this.orm = useService("orm");
        // Ignore the answer for a record that is no longer the selected one.
        this.keepLast = new KeepLast();
        this.state = useState({
            models: [],
            model: false,
            resId: false,
            data: null,
            loading: false,
            onlyAffected: true,
            reply: "",
            restored: false,
        });

        onWillStart(async () => {
            const models = await this.orm.call(
                "ai.privacy.engine",
                "get_preview_models",
                [],
            );
            this.state.models = models;
            const defaultModel = this.props.action?.context?.default_model;
            if (defaultModel && models.some((m) => m.model === defaultModel)) {
                this.state.model = defaultModel;
            } else if (models.length) {
                this.state.model = models[0].model;
            }
        });
    }

    get visibleFields() {
        const fields = this.state.data?.fields || [];
        return this.state.onlyAffected ? fields.filter((f) => Boolean(f.action)) : fields;
    }

    get payloadJson() {
        if (!this.state.data) {
            return "";
        }
        return JSON.stringify(this.state.data.payload, null, 2);
    }

    get actionCounters() {
        const counts = {};
        for (const field of this.state.data?.fields || []) {
            if (field.action) {
                counts[field.action] = (counts[field.action] || 0) + 1;
            }
        }
        return Object.entries(counts).map(([action, count]) => ({
            action,
            count,
            ...this.actionMeta(action),
        }));
    }

    actionMeta(action) {
        return ACTION_META[action] || { label: action, cls: "text-bg-secondary" };
    }

    onModelChange(ev) {
        this.state.model = ev.target.value || false;
        this.onRecordSelected(false);
    }

    async onRecordSelected(resId) {
        Object.assign(this.state, {
            resId: resId || false,
            data: null,
            reply: "",
            restored: false,
            loading: Boolean(resId),
        });
        // Always go through KeepLast, so that clearing also cancels a pending load.
        const request = resId
            ? this.orm.call("ai.privacy.engine", "get_preview_data", [this.state.model, resId])
            : Promise.resolve(null);
        try {
            this.state.data = await this.keepLast.add(request);
        } finally {
            this.state.loading = false;
        }
        if (this.state.data) {
            this.buildSampleReply();
        }
    }

    buildSampleReply() {
        const jsonText = JSON.stringify(this.state.data?.payload || {});
        const matches = jsonText.match(/\[[A-Z][A-Z0-9_]*_\d+(?:_[A-Z]+)?\]/g) || [];
        const uniqueTokens = [...new Set(matches)];
        if (uniqueTokens.length) {
            this.state.reply = _t(
                "AI analysis: %s should be reviewed before the next order.",
                uniqueTokens.join(", "),
            );
        } else {
            this.state.reply = _t(
                "AI analysis: No reversible tokens were detected in the outbound payload.",
            );
        }
        this.state.restored = false;
    }

    async onRestore() {
        if (!this.state.data?.session_key || !this.state.reply) {
            return;
        }
        this.state.restored = await this.orm.call(
            "ai.privacy.engine",
            "restore_response",
            [this.state.reply, this.state.data.session_key],
            { context_source: "manual_preview" },
        );
    }
}

registry.category("actions").add("ai_privacy_guard.privacy_preview", PrivacyPreview);
