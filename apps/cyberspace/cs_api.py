# Client for the cyberspace.online public API (https://api.cyberspace.online).
#
# Endpoints and auth follow the open-source terminal client,
# github.com/unremarkablegarden/cyberspace-opentui:
#   POST /v1/auth/login    {email, password}  -> {data: {idToken, refreshToken}}
#   POST /v1/auth/refresh  {refreshToken}     -> {data: {idToken, refreshToken?}}
#   GET  /v1/users/me                          -> {data: User}
#   GET  /v1/posts?limit&cursor                -> {data: [Post], meta: {cursor}}
#   GET  /v1/posts/{id}/replies?limit&cursor   -> {data: [Reply], meta: {cursor}}
#   POST /v1/posts    {content}                -> {data: {postId, slug}}
#   POST /v1/replies  {postId, content, parentReplyId?} -> {data: {replyId}}
# Authenticated calls send "Authorization: Bearer <idToken>". Errors come back
# as {error: {code, message}}.
#
# Requests run one at a time on a non-blocking fetch, pumped by update() once
# per frame, so the UI keeps drawing while the network is busy.

import json

from cs_text import url_quote

HOST = "api.cyberspace.online"


class ApiError(Exception):
    def __init__(self, message, status=None, code=None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


def _error_from(status, payload):
    message = None
    code = None
    if isinstance(payload, dict):
        err = payload.get("error")
        if isinstance(err, dict):
            message = err.get("message")
            code = err.get("code")
        message = message or payload.get("message")
    return ApiError(message or ("HTTP " + str(status)), status, code)


class _Job:
    def __init__(self, method, path, body, auth, ok, fail):
        self.method = method
        self.path = path
        self.body = body
        self.auth = auth
        self.ok = ok
        self.fail = fail
        self.retried = False


class Api:
    def __init__(self, fetch_class, on_tokens=None, on_auth_lost=None):
        # fetch_class: AsyncFetch (from the firmware's fetch module).
        # on_tokens(id_token, refresh_token): called when tokens change.
        # on_auth_lost(): called when the session can't be refreshed.
        self._fetch = fetch_class(HOST)
        self._queue = []
        self._job = None
        self._result = None
        self.id_token = None
        self.refresh_token = None
        self._on_tokens = on_tokens
        self._on_auth_lost = on_auth_lost

    @property
    def busy(self):
        return self._job is not None or bool(self._queue)

    def set_tokens(self, id_token, refresh_token):
        self.id_token = id_token
        if refresh_token:
            self.refresh_token = refresh_token
        if self._on_tokens:
            self._on_tokens(self.id_token, self.refresh_token)

    def cancel_all(self):
        self._queue = []
        if self._job:
            self._job = None
            self._fetch.reset()

    # ---- endpoints ------------------------------------------------------

    def login(self, email, password, ok, fail):
        def done(payload):
            data = payload.get("data") or {}
            if not data.get("idToken"):
                fail(ApiError("login response had no token"))
                return
            self.set_tokens(data["idToken"], data.get("refreshToken"))
            ok(data)
        self._add("POST", "v1/auth/login", {"email": email, "password": password}, False, done, fail)

    def refresh(self, ok, fail):
        if not self.refresh_token:
            fail(ApiError("not signed in", 401))
            return

        def done(payload):
            data = payload.get("data") or {}
            if not data.get("idToken"):
                fail(ApiError("refresh response had no token", 401))
                return
            self.set_tokens(data["idToken"], data.get("refreshToken"))
            ok(data)
        self._add("POST", "v1/auth/refresh", {"refreshToken": self.refresh_token}, False, done, fail)

    def me(self, ok, fail):
        self._add("GET", "v1/users/me", None, True, lambda p: ok(p.get("data") or {}), fail)

    def posts(self, ok, fail, cursor=None, limit=20):
        path = "v1/posts?limit=" + str(limit)
        if cursor:
            path += "&cursor=" + url_quote(cursor)
        self._add("GET", path, None, True, lambda p: ok(p.get("data") or [], _cursor(p)), fail)

    def replies(self, post_id, ok, fail, cursor=None, limit=50):
        path = "v1/posts/" + url_quote(post_id) + "/replies?limit=" + str(limit)
        if cursor:
            path += "&cursor=" + url_quote(cursor)
        self._add("GET", path, None, True, lambda p: ok(p.get("data") or [], _cursor(p)), fail)

    def create_post(self, content, ok, fail):
        self._add("POST", "v1/posts", {"content": content}, True, lambda p: ok(p.get("data") or {}), fail)

    def create_reply(self, post_id, content, ok, fail, parent_reply_id=None):
        body = {"postId": post_id, "content": content}
        if parent_reply_id:
            body["parentReplyId"] = parent_reply_id
        self._add("POST", "v1/replies", body, True, lambda p: ok(p.get("data") or {}), fail)

    # ---- request machinery ---------------------------------------------

    def _add(self, method, path, body, auth, ok, fail):
        self._queue.append(_Job(method, path, body, auth, ok, fail))

    def _start(self, job):
        headers = {"Accept": "application/json"}
        data = None
        if job.body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(job.body).encode("utf-8")
        if job.auth and self.id_token:
            headers["Authorization"] = "Bearer " + self.id_token
        self._job = job
        self._result = None
        f = self._fetch
        f.on_complete(self._complete)
        f.on_error(self._error)
        # Always pass the method: AsyncFetch remembers the last one used.
        f.fetch(job.path, headers=headers, data=data, method=job.method)

    def _payload(self, f):
        try:
            return f.to_json()
        except (ValueError, TypeError):
            return None

    def _complete(self, f):
        self._result = (f.http_status, self._payload(f))

    def _error(self, f):
        # Called for any status but 200. Returning True stops AsyncFetch raising.
        self._result = (f.http_status, self._payload(f))
        return True

    def update(self):
        # Pump the current request; call once per frame.
        if self._job is None:
            if not self._queue:
                return
            self._start(self._queue.pop(0))

        job = self._job
        try:
            self._fetch.update()
        except Exception as e:  # noqa: BLE001 - network, TLS or timeout errors
            self._fetch.reset()
            self._job = None
            msg = str(e) or type(e).__name__
            job.fail(ApiError("network: " + msg))
            return

        if self._result is None:
            return  # still fetching

        status, payload = self._result
        self._result = None
        self._job = None

        if status is not None and 200 <= status < 300:
            job.ok(payload if isinstance(payload, dict) else {})
            return

        if status == 401 and job.auth and not job.retried and self.refresh_token:
            # Token expired: refresh once, then re-queue the request first.
            job.retried = True

            def again(_):
                self._queue.insert(0, job)

            def lost(err):
                if self._on_auth_lost:
                    self._on_auth_lost()
                job.fail(ApiError("session expired, sign in again", 401))
            self._queue.insert(0, _Job("POST", "v1/auth/refresh",
                                       {"refreshToken": self.refresh_token}, False,
                                       lambda p: self._refreshed(p, again, lost), lost))
            return

        if status == 401 and job.auth and self._on_auth_lost:
            self._on_auth_lost()
        job.fail(_error_from(status, payload))

    def _refreshed(self, payload, ok, fail):
        data = payload.get("data") or {}
        if not data.get("idToken"):
            fail(ApiError("refresh failed", 401))
            return
        self.set_tokens(data["idToken"], data.get("refreshToken"))
        ok(data)


def _cursor(payload):
    meta = payload.get("meta") if isinstance(payload, dict) else None
    if isinstance(meta, dict):
        return meta.get("cursor")
    return None
