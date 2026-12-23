import threading
import time


class RateLimiter:
    def __init__(self, min_interval, max_requests=None, time_window=None):
        self.min_interval = min_interval
        self.max_requests = max_requests
        self.time_window = time_window
        self.request_times = []
        self.lock = threading.Lock()

    def time_until_request_allowed(self):
        with self.lock:
            current_time = time.monotonic()
            time_since_last_request = (
                current_time - self.request_times[-1]
                if self.request_times
                else float("inf")
            )
            #  self.request_times = [t for t in self.request_times if current_time - t < self.time_window]
            wait = self.min_interval - time_since_last_request
            if wait > 0:
                return wait
            else:
                self.request_times.append(current_time)
                return 0

    def wait_for_slot(self):
        waiting_time = self.time_until_request_allowed()
        while waiting_time > 0:
            time.sleep(waiting_time)
            waiting_time = self.time_until_request_allowed()
