# Live voice

A person talks out loud with Masscer from any page. A fast voice model (OpenAI Live API) does the talking. It never answers questions itself: every question or request goes to one of the person's agents as a normal agent task, in that agent's own conversation, and the voice says the agent's answer when it arrives. Several agents can work at the same time.

## Rules

- **Who can use it:** users with the `live-voice-chat` feature flag and `can-use-chat`, from the "Talk live" button in the sidebar. It is not in the widget or WhatsApp, and there is no call button inside a chat.
- **Which agents:** every conversational agent the person can use (`live_agents` in `server/api/ai_layers/live_voice.py`), up to `MAX_AGENTS`. Platform and compliance assistants are left out. A person with no agents can't start a call.
- **Choosing the agent:** the helper ("delegate") model gets each agent's name and description and picks one for each request, or uses the one the person names. Its one work tool is `send_to_agent(agent, task)`.
- **Conversations:** the first task for an agent in a call creates a new conversation (`live/conversation/`). Later tasks for that agent in the same call continue it. The task is started through the normal agent task endpoint with the person's own token, so the same access rules apply.
- **Parallel work:** different agents run at the same time. A second request for an agent that is still busy waits for that agent only.
- **Answers:** the session hears about a finished task from the Redis `notifications` channel (`agent_loop_finished`, or an `error` on `agent_events_channel`) and matches it by conversation. It waits for a pause before speaking it and says which agent it is from. If the call has ended, the answer is only in that agent's conversation.
- **Voice and model:** each person chooses them in Settings, Preferences (`UserPreferences.live_model`, `UserPreferences.live_voice`). An empty value means the default. The choices and defaults are in `live_voice.py`, and a new live model also needs a price in `LIVE_MODEL_PRICING_USD_PER_MINUTE`. The delegate model is the same for everyone.
- **What is saved:** tasks and agent answers, as messages in each agent's conversation. Small talk with the voice is not saved.
- **Ending:** the person ends the call with the End button or by saying goodbye. The delegate model can call `end_call`, and the session also ends when the person's own words end in a goodbye phrase (`GOODBYE` in `streaming/server/live/session.py`, Spanish and English only). It closes once the voice has finished its goodbye. Tasks still running keep going.
- **Limits:** a call ends after 2 minutes with no speech and no running task, and after 60 minutes in any case. One call per person: starting a second one ends the first.
- **Billing:** Masscer's OpenAI key pays. When a call ends, the streaming server reports its length and the delegate model's tokens to Django, which charges the person's organization (`live_voice` and `llm_interaction` consumption). A blocked subscription or empty wallet refuses the call before it starts. Agent tasks are billed as usual.
- **Setup:** the streaming server needs `OPENAI_API_KEY`, and both servers need the same `INTERNAL_MCP_INTROSPECT_TOKEN`. Without them the call is refused as unavailable, so that no unbilled call can run.
- **Browser:** the call lives in `Layout` (`components/LiveVoice`), so it survives moving between pages. The sidebar button only toggles it through `modules/liveVoiceStore.ts`.

## Testing

Backend rules: `./taskfile.sh test api.ai_layers.tests_live_voice`.

The session itself needs the real OpenAI Live API. Connect a WebSocket client to `/live/ws`, send `{"type": "start", "token", "timezone", "locale"}`, then stream 16 kHz mono 16-bit PCM in binary frames (speech made with the speech API works), with silence between phrases. Expect `ready`, `line`, `task` and `ended` events and binary audio back. Each run costs real money.

## Known Gaps

- A running task can't be changed or stopped by voice.
- Every call starts new conversations. It can't continue a conversation from an earlier call.
- The voice doesn't know what was said in earlier calls or chats.
- There is no record of a call besides its tasks and charges.
- Billing is checked only when the call starts.
- The goodbye phrases cover Spanish and English. In other languages the call ends only when the delegate model calls `end_call`, which it does not do reliably.
- Video input (`gpt-live-1.2`) is not supported. It needs WebRTC instead of the WebSocket relay.
- A chosen voice can't be previewed in the settings.
- There are no automated tests for the streaming server's session code or the browser audio code.
