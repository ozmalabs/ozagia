"""Follow a remote-owned local service turn without tying it to client lifetime."""
from ozagia.harness.agent_service import call


def request(path, op, **data):
    reply = call(path, op, timeout=1, **data)
    if not reply.get('ok'):
        raise ValueError(reply.get('error', 'Agent service request failed.'))
    return reply


def follow(path, session, closing, render):
    previous = None
    while not closing.is_set():
        snapshot = request(path, 'session', session=session)
        if snapshot != previous:
            render(snapshot)
            previous = snapshot
        if snapshot['state'] != 'running':
            return
        closing.wait(.2)
