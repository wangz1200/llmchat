import datetime
import time


class Date:

    def __init__(self):
        super().__init__()

    def now(self):
        n = int(time.time())
        return n

    def str_(self):
        n = datetime.datetime.now()
        return n.strftime("%Y-%m-%d %H:%M:%S")


date = Date()

