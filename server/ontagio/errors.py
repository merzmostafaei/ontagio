class Refused(ValueError):
    """An expected "no". The code is translated by the page; the status goes to the browser.
    keep: what the transaction wrote before stays (used to count wrong tries)."""
    def __init__(self, code, status=400, keep=False):
        super().__init__(code)
        self.status, self.keep = status, keep
