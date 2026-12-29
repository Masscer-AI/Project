sessions: dict[int, object] = {}


def add(session) -> None:
    earlier = sessions.get(session.user_id)
    if earlier is not None:
        earlier.finish("replaced")
    sessions[session.user_id] = session


def remove(session) -> None:
    if sessions.get(session.user_id) is session:
        del sessions[session.user_id]


def agent_event(event_type: str, event: dict) -> None:
    crashed = event_type == "agent_events_channel" and event.get("type") == "error"
    if event_type != "agent_loop_finished" and not crashed:
        return
    for session in sessions.values():
        session.agent_finished({**event, "status": "error"} if crashed else event)
