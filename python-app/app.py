import os
import time
import math
import socket
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from flask import Flask, jsonify, request
import requests

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger(__name__)

app = Flask(__name__)
APP_VERSION = os.getenv("APP_VERSION", "1.0")


def calculate_primes(duration_seconds: float) -> tuple[int, float]:
    start = time.perf_counter()
    count = 0
    num = 2
    while (time.perf_counter() - start) < duration_seconds:
        is_prime = True
        limit = int(math.isqrt(num))
        for i in range(2, limit + 1):
            if num % i == 0:
                is_prime = False
                break
        if is_prime:
            count += 1
        num += 1
    elapsed = round(time.perf_counter() - start, 2)
    return count, elapsed


@app.route("/api/message", methods=["GET"])
def api_message():
    return jsonify({
        "message": "Hello from Python v2.0 (Rolling Update)!",
        "application": "Kubernetes homework"
    })


@app.route("/api/info", methods=["GET"])
def api_info():
    return jsonify({
        "hostname": socket.gethostname(),
        "version": APP_VERSION
    })


@app.route("/api/compute", methods=["GET"])
def api_compute():
    raw_seconds = request.args.get("seconds", default="2")
    try:
        seconds = float(raw_seconds)
    except ValueError:
        seconds = 2.0

    seconds = max(0.1, min(seconds, 15.0))
    result, elapsed = calculate_primes(seconds)

    return jsonify({
        "hostname": socket.gethostname(),
        "execution_time": elapsed,
        "calculation": "prime numbers",
        "result": result
    })


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"}), 200


def send_single_request(url: str, duration: float, req_id: int):
    try:
        resp = requests.get(
            f"{url}/api/compute",
            params={"seconds": duration},
            timeout=duration + 15
        )
        resp.raise_for_status()
        data = resp.json()
        logger.info(
            "Req #%d -> 200 | host=%s | time=%ss | primes=%s",
            req_id, data.get("hostname"), data.get("execution_time"), data.get("result")
        )
    except Exception as exc:
        logger.error("Req #%d FAILED: %s", req_id, exc)


def run_load_generator():
    backend_url = os.getenv("BACKEND_URL", "http://python-backend:5050").rstrip("/")
    request_interval = float(os.getenv("REQUEST_INTERVAL", "1"))
    compute_duration = float(os.getenv("COMPUTE_DURATION", "5"))
    concurrent_requests = int(os.getenv("CONCURRENT_REQUESTS", "3"))

    logger.info(
        "Starting load-generator | BACKEND_URL=%s | INTERVAL=%ss | DURATION=%ss | CONCURRENCY=%d",
        backend_url, request_interval, compute_duration, concurrent_requests
    )

    batch = 0
    while True:
        batch += 1
        logger.info("--- Starting batch #%d (%d concurrent requests) ---", batch, concurrent_requests)
        with ThreadPoolExecutor(max_workers=concurrent_requests) as executor:
            futures = [
                executor.submit(send_single_request, backend_url, compute_duration, i + 1)
                for i in range(concurrent_requests)
            ]
            for future in as_completed(futures):
                future.result()
        time.sleep(request_interval)


if __name__ == "__main__":
    mode = os.getenv("APP_MODE", "server").strip().lower()
    if mode == "load-generator":
        run_load_generator()
    else:
        logger.info("Starting Python backend server (version %s) on port 5000", APP_VERSION)
        app.run(host="0.0.0.0", port=5000, threaded=True)
