sessions: dict[str, object] = {}


def add(session) -> None:
    earlier = sessions.get(session.conversation_id)
    if earlier is not None:
        earlier.finish("replaced")
    sessions[session.conversation_id] = session


def remove(session) -> None:
    if sessions.get(session.conversation_id) is session:
        del sessions[session.conversation_id]


def agent_event(event_type: str, event: dict) -> None:
    crashed = event_type == "agent_events_channel" and event.get("type") == "error"
    if event_type != "agent_loop_finished" and not crashed:
        return
    session = sessions.get(str(event.get("conversation_id")))
    if session is not None:
        session.agent_finished({**event, "status": "error"} if crashed else event)
