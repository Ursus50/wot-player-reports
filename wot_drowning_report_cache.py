"""Short-lived history of the current WoT account, owned by the garage UI."""


class HistoryCache(object):
    def __init__(self, read_records):
        self._read = read_records
        self.clear()

    def clear(self):
        self.account = None
        self._rows = None
        self._pending = None
        self._show = None

    def request(self, account, show=None):
        if self.account != account:
            self.clear()
            self.account = account
        if self._rows is not None:
            if show is not None:
                show(self._rows)
            return
        # A click during prefetch should reuse that read and display the latest page.
        if show is not None:
            self._show = show
        if self._pending is not None:
            return

        token = self._pending = object()

        def finished(rows):
            # A send or account change can invalidate an in-flight read.
            if self._pending is not token:
                return
            self._pending = None
            self._rows = rows  # None permits a retry. An empty list is a valid result.
            display, self._show = self._show, None
            if display is not None:
                display(rows)

        self._read("history", account, finished)
