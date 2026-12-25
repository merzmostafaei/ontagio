class Refused(ValueError):
    """An expected "no". The code is translated by the page; the status goes to the browser."""
    def __init__(self, code, status=400):
        super().__init__(code)
        self.status = status
