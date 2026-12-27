#!/usr/bin/env python3
"""Publish simulated DHT11 readings with the RoomIoT Python SDK."""
import argparse
import logging
import random

from roomiot_pub import RoomIoTPublisher


def read_sensor():
    # Replace with your own sensor reading code.
    return {"temp": round(random.uniform(21.0, 24.0), 1), "hum": round(random.uniform(45.0, 55.0), 1)}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--broker", default="roomiot.local")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--topic", default="roomiot/sensors/dht11")
    ap.add_argument("--node", default="python-node")
    ap.add_argument("--interval", type=float, default=60)
    ap.add_argument("--once", action="store_true", help="publish one reading and exit")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

    pub = RoomIoTPublisher(a.broker, a.topic, port=a.port, sampling_interval_s=a.interval, node=a.node,
                           metadata={"driver_id": "dht11", "readings": ["temp", "hum"]})

    def read_and_log():
        sample = read_sensor()
        logging.info("reading %s", sample)
        return sample

    if a.once:
        with pub:
            pub.publish(read_and_log())
    else:
        pub.run_every(a.interval, read_and_log)


if __name__ == "__main__":
    main()
