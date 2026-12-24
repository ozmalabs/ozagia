"""Reviewed, single-dispatch local chat. Hold chat_directory until all workers exit."""
from contextlib import closing, contextmanager
from hashlib import sha256
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import secrets
import sqlite3
import stat

from ozagia import native_local_read as local
from ozagia.native_ollama import _fields


CAP = 16384
OPTIONS = dict(temperature=0, num_ctx=2048, num_predict=128)
RESERVE = OPTIONS['num_ctx'] + OPTIONS['num_predict']
CONTEXT_BYTES = 1536
CONTEXT_TURNS = 4


@contextmanager
def chat_directory(path: Path):
    """Lock a dedicated private directory, including during SQLite journal recovery."""
    import fcntl

    if not path.is_absolute() or '..' in path.parts or path == path.parent:
        raise ValueError('expected absolute private path')
    uid = os.geteuid()
    for parent in reversed(path.parents):
        info = parent.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, uid)
                or (info.st_mode & 0o022 and not info.st_mode & stat.S_ISVTX)):
            raise ValueError('unsafe ancestor')
    path.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != uid or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError('expected owner-only directory')
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        names = set(os.listdir(fd))
        if names and names not in ({'scope', 'chat.db'}, {'scope', 'chat.db', 'chat.db-journal'}):
            raise ValueError('unexpected or incomplete chat state')
        for name in names:
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != uid or info.st_nlink != 1
                    or stat.S_IMODE(info.st_mode) != 0o600):
                raise ValueError('unsafe chat file')
        yield path
    finally:
        os.close(fd)


def _hash(value):
    return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _question(text):
    if not isinstance(text, str) or not text.strip() or not text.isprintable() or len(text.encode()) > 512:
        raise ValueError('expected a visible question of 1–512 UTF-8 bytes')


def _chat(body):
    # local.request gives paths other than /api/generate a two-second metadata timeout.
    client = HTTPConnection(local.HOST, local.PORT, timeout=90)
    try:
        client.request('POST', '/api/chat', json.dumps(body), {'Content-Type': 'application/json'})
        with client.getresponse() as response:
            data = response.read(65537)
            if response.status != 200 or len(data) > 65536:
                raise ValueError('invalid local chat response')
            return json.loads(data.decode('utf-8'), object_pairs_hook=_fields)
    finally:
        client.close()


def _validate(answer, sent, received):
    if (not isinstance(answer, str) or not answer.strip() or len(answer.encode()) > 4096
            or any(c != '\n' and not c.isprintable() for c in answer)
            or type(sent) is not int or not 1 <= sent <= OPTIONS['num_ctx']
            or type(received) is not int or not 1 <= received <= OPTIONS['num_predict']):
        raise ValueError('invalid chat evidence')


class ChatOwner:
    def __init__(self, root: Path, model: str):
        if not isinstance(model, str) or not model.strip() or not model.isprintable() or len(model.encode()) > 256:
            raise ValueError('invalid model')
        self.model = model
        self.digest = local.installed(model)
        self._verify()
        self.path = root / 'chat.db'
        marker = root / 'scope'
        fresh = not marker.exists()
        if fresh:
            with os.fdopen(os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as stream:
                stream.write(secrets.token_bytes(32))
                stream.flush()
                os.fsync(stream.fileno())
            os.close(os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        if marker.stat().st_size != 32:
            raise ValueError('invalid chat scope')
        self.binding = _hash([1, marker.read_bytes().hex(), local.HOST, local.PORT, model, self.digest,
                              CAP, OPTIONS, CONTEXT_BYTES, CONTEXT_TURNS])
        if fresh:
            with self._transaction() as db:
                db.execute('CREATE TABLE session (binding TEXT PRIMARY KEY, turns INTEGER) STRICT')
                db.execute('INSERT INTO session VALUES (?, 0)', (self.binding,))
                db.execute('''CREATE TABLE turns (id INTEGER PRIMARY KEY, question TEXT NOT NULL,
                              answer TEXT, status TEXT NOT NULL, input INTEGER, output INTEGER) STRICT''')
            fd = os.open(root, os.O_DIRECTORY | os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        self.history()

    def _verify(self):
        if not local._local_completion(self.model, self.digest):
            raise ValueError('local completion model changed or unavailable')

    @contextmanager
    def _transaction(self):
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=rw', uri=True)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA synchronous=FULL')
            db.execute('BEGIN IMMEDIATE')
            yield db

    def _snapshot(self, db):
        session, = db.execute('SELECT binding, turns FROM session')
        if session['binding'] != self.binding:
            raise ValueError('chat scope changed')
        history = []
        remaining = CAP
        for row in db.execute('SELECT * FROM turns ORDER BY id'):
            turn = dict(row)
            if turn.pop('id') != len(history) + 1 or remaining < RESERVE:
                raise ValueError('invalid chat ledger')
            _question(turn['question'])
            evidence = turn['answer'], turn['input'], turn['output']
            if turn['status'] == 'completed':
                _validate(*evidence)
                remaining -= turn['input'] + turn['output']
            elif (turn['status'] == 'unknown' and evidence == (None, None, None)
                  and row['id'] == session['turns']):
                remaining -= RESERVE
            else:
                raise ValueError('invalid turn')
            history.append(turn)
        if len(history) != session['turns']:
            raise ValueError('incomplete chat history')
        return history, remaining

    def history(self):
        with self._transaction() as db:
            return self._snapshot(db)[0]

    def _review(self, db, question):
        history, remaining = self._snapshot(db)
        if history and history[-1]['status'] == 'unknown':
            raise ValueError('unknown outcome; no retry')
        if remaining < RESERVE:
            raise ValueError('chat budget exhausted')
        messages = [dict(role='user', content=question)]
        size = len(question.encode())
        for turn in reversed(history[-CONTEXT_TURNS:]):
            size += len(turn['question'].encode()) + len(turn['answer'].encode())
            if size > CONTEXT_BYTES:
                break
            messages[:0] = [dict(role='user', content=turn['question']),
                            dict(role='assistant', content=turn['answer'])]
        body = dict(model=self.model, messages=messages, stream=False, options=OPTIONS.copy())
        preview = dict(revision=_hash([self.binding, history, body]), model=self.model, digest=self.digest,
                       reserve=RESERVE, remaining=remaining, context_turns=len(messages) // 2)
        return preview, body, len(history) + 1

    def preview(self, question):
        _question(question)
        self._verify()
        with self._transaction() as db:
            return self._review(db, question)[0]

    def send(self, question, revision):
        _question(question)
        self._verify()
        with self._transaction() as db:
            review, body, ident = self._review(db, question)
            if revision != review['revision']:
                raise ValueError('stale chat review')
            db.execute('UPDATE session SET turns=?', (ident,))
            db.execute("INSERT INTO turns(id,question,status) VALUES (?,?,'unknown')", (ident, question))

        # Commit the hold first. Only this invocation may settle it, never recovery.
        try:
            reply = _chat(body)
            message = reply['message']
            if (reply.get('error') or reply['model'] != self.model or reply['done'] is not True
                    or reply['done_reason'] != 'stop'
                    or message['role'] != 'assistant' or message.get('tool_calls') or message.get('images')
                    or reply.get('remote_model') or reply.get('remote_host')):
                return
            answer, sent, received = message['content'], reply['prompt_eval_count'], reply['eval_count']
            _validate(answer, sent, received)
            self._verify()
        except (HTTPException, OSError, ValueError, LookupError, TypeError, AttributeError, RecursionError):
            return  # No trustworthy evidence. Keep the durable unknown and full hold.
        with self._transaction() as db:
            db.execute("""UPDATE turns SET status='completed',answer=?,input=?,output=?
                          WHERE id=? AND status='unknown'""", (answer, sent, received, ident))
