# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

import copy
import logging
import uuid

from odoo import api, models
from odoo.modules.registry import Registry

from ..tools.custom_provider import (
    request_custom_completion,
    resolve_custom_provider_config,
)
from ..tools.message_scrubber import (
    restore_assistant_message,
    scrub_completion_payload,
)
from ..tools.turn_session import (
    get_or_create_turn,
    privacy_turn,
    scoped_privacy_turn,
)

_logger = logging.getLogger(__name__)


def _schedule_custom_submission(session, cfg, payload, request_uuid, callback_type):
    dbname = session.env.cr.dbname
    user_id = session.env.uid
    guest_id = session.request_guest_id.id if session.request_guest_id else False
    context = session.request_context or {}
    timeout = payload.get("timeout") or cfg["timeout"]

    @session.env.cr.postcommit.add
    def submit_custom():
        try:
            result = request_custom_completion(
                cfg,
                payload.get("messages"),
                payload.get("instructions") or "",
                tools=payload.get("tools"),
                schema=payload.get("schema"),
                timeout=timeout,
            )
        except Exception:  # noqa: BLE001
            _logger.exception(
                "Custom AI provider request %s failed", request_uuid
            )
            result = False

        with Registry(dbname).cursor() as cr:
            env = api.Environment(cr, user_id, context)
            if guest_id:
                env = env(
                    context={
                        **env.context,
                        "guest": env["mail.guest"].browse(guest_id),
                    }
                )
            rec = (
                env["ai.session"]
                .sudo()
                .search(
                    [
                        ("request_uuid", "=", request_uuid),
                        ("loop_state", "=", "waiting_model"),
                    ],
                    limit=1,
                )
            )
            if not rec:
                return
            if result is False and callback_type == "channel_name":
                rec.unlink()
                return
            comp_env = rec._get_completion_env()
            comp_env.transaction.default_env = comp_env
            rec.with_env(comp_env)._process_completion_result(result)


class AiSessionPrivacy(models.Model):
    _inherit = "ai.session"

    def _privacy_scope_key(self) -> str:
        root = self._root_session()
        return f"session:{root.id}"

    @api.model
    def _get_direct_response(
        self,
        instructions,
        message,
        tools=None,
        record=None,
        agent_id=None,
        on_item_callback=None,
        timeout=60,
        **completion_options,
    ):
        with privacy_turn(self.env):
            ctx = (
                {"ai_privacy_agent_id": agent_id}
                if agent_id
                else {}
            )
            return super(
                AiSessionPrivacy, self.with_context(**ctx)
            )._get_direct_response(
                instructions=instructions,
                message=message,
                tools=tools,
                record=record,
                agent_id=agent_id,
                on_item_callback=on_item_callback,
                timeout=timeout,
                **completion_options,
            )

    def _get_completions(
        self,
        messages,
        instructions,
        tools=None,
        timeout=60,
        **options,
    ):
        turn, _ = get_or_create_turn(self.env)
        scrubbed_msgs, scrubbed_instr = scrub_completion_payload(
            self.env, turn, messages, instructions
        )
        cfg = resolve_custom_provider_config(
            self.env,
            agent=self.agent_id if len(self) == 1 else None,
            agent_id=self.env.context.get("ai_privacy_agent_id"),
        )
        if cfg:
            response = request_custom_completion(
                cfg,
                scrubbed_msgs,
                str(scrubbed_instr),
                tools=tools,
                schema=options.get("schema"),
                timeout=timeout,
            )
        else:
            response = super()._get_completions(
                scrubbed_msgs,
                str(scrubbed_instr),
                tools=tools,
                timeout=timeout,
                **options,
            )
        if isinstance(response, dict) and isinstance(response.get("result"), dict):
            response = dict(response)
            response["result"] = restore_assistant_message(
                self.env,
                turn,
                response["result"],
                has_schema=bool(options.get("schema")),
            )
        return response

    def _submit_agent_request(self, message=None):
        with scoped_privacy_turn(self.env, self._privacy_scope_key()):
            return super()._submit_agent_request(message=message)

    def _save_and_submit_request(
        self,
        payload,
        *,
        callback_type,
        request_round,
        request_round_limit,
        state,
    ):
        self.ensure_one()
        with scoped_privacy_turn(self.env, self._privacy_scope_key()) as turn:
            scrubbed_payload = copy.deepcopy(payload)
            scrubbed_msgs, scrubbed_instr = scrub_completion_payload(
                self.env,
                turn,
                scrubbed_payload.get("messages"),
                scrubbed_payload.get("instructions"),
            )
            scrubbed_payload["messages"] = scrubbed_msgs
            scrubbed_payload["instructions"] = str(scrubbed_instr)

            root_agent = self._root_session().agent_id
            cfg = resolve_custom_provider_config(self.env, agent=root_agent)
            if not cfg:
                return super()._save_and_submit_request(
                    scrubbed_payload,
                    callback_type=callback_type,
                    request_round=request_round,
                    request_round_limit=request_round_limit,
                    state=state,
                )

            guest = self.env.context.get("guest")
            request_uuid = str(uuid.uuid4())
            state_copy = dict(state or {})
            state_copy["callback_type"] = callback_type
            self.write(
                {
                    "loop_state": "waiting_model",
                    "request_uuid": request_uuid,
                    "request_webhook_secret": uuid.uuid4().hex,
                    "request_round": request_round,
                    "request_round_limit": request_round_limit,
                    "request_payload": scrubbed_payload,
                    "request_user_id": self.env.uid,
                    "request_guest_id": guest.id if guest else False,
                    "request_context": self._get_request_context_snapshot(),
                    "resume_token": False,
                    "pending_tool_call": False,
                    "state": state_copy,
                }
            )
            self._publish_response_state()
            _schedule_custom_submission(
                self, cfg, scrubbed_payload, request_uuid, callback_type
            )

    def _process_completion_result(self, llm_result):
        self.ensure_one()
        with scoped_privacy_turn(self.env, self._privacy_scope_key()) as turn:
            restored_result = llm_result
            if isinstance(llm_result, dict) and isinstance(
                llm_result.get("result"), dict
            ):
                has_schema = bool(
                    (self.sudo().request_payload or {}).get("schema")
                )
                restored_result = dict(llm_result)
                restored_result["result"] = restore_assistant_message(
                    self.env,
                    turn,
                    llm_result["result"],
                    has_schema=has_schema,
                )
            return super()._process_completion_result(restored_result)

    def _resume_pending_interaction(
        self, response, ai_session_config=None, *, automatic=False
    ):
        self.ensure_one()
        with scoped_privacy_turn(self.env, self._privacy_scope_key()):
            return super()._resume_pending_interaction(
                response,
                ai_session_config=ai_session_config,
                automatic=automatic,
            )
