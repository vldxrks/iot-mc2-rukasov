"""Симулятор холодильного складу: 2 сенсори температури, охолодження приймальної камери, GPS рефрижератора."""
import json
import os
import random
import socket
import time

import paho.mqtt.client as mqtt

HOST = os.getenv("MQTT_HOST", "localhost")
USER = os.getenv("MQTT_USER", "iot")
PASSWORD = os.getenv("MQTT_PASSWORD", "change_me")
PERIOD = float(os.getenv("PERIOD", "5"))

WAREHOUSE = (50.4501, 30.5234)
START = (50.4621, 30.5054)  # приблизно 1,8 км від складу

state = {"scenario": "normal", "cooling": False, "drift": 0.0}


def client(name):
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=name)
    c.username_pw_set(USER, PASSWORD)
    return c


def connect(c):
    while True:
        try:
            c.connect(HOST, 1883, keepalive=10)
            c.loop_start()
            return
        except OSError:
            time.sleep(2)


def on_connect(c, userdata, flags, reason, properties):
    c.subscribe([("cold/receiving/cooling/set", 1), ("cold/sim/scenario", 1)])
    c.publish("cold/receiving/cooling/state", "ON" if state["cooling"] else "OFF", retain=True)


def on_message(c, userdata, msg):
    value = msg.payload.decode()
    if msg.topic == "cold/receiving/cooling/set":
        state["cooling"] = value == "ON"
        c.publish("cold/receiving/cooling/state", value, retain=True)
    else:
        state["scenario"] = value
        if value == "normal":
            state["drift"] = 0.0
    print(msg.topic, value)


def truck_online(c, userdata, flags, reason, properties):
    c.publish("cold/truck/status", "online", qos=1, retain=True)


def route(step):
    """Цикл: 24 кроки до складу, 12 на місці, 24 назад, 12 далеко."""
    s = step % 72
    if s < 24:
        k = s / 24
    elif s < 36:
        k = 1.0
    elif s < 60:
        k = 1 - (s - 36) / 24
    else:
        k = 0.0
    return tuple(a + (b - a) * k for a, b in zip(START, WAREHOUSE))


def main():
    sensors = client("cold-sensors")
    sensors.on_connect = on_connect
    sensors.on_message = on_message
    truck = client("cold-truck")
    truck.will_set("cold/truck/status", "offline", qos=1, retain=True)
    truck.on_connect = truck_online
    truck.reconnect_delay_set(min_delay=30, max_delay=30)
    connect(sensors)
    connect(truck)

    step = 0
    while True:
        scenario = state["scenario"]
        t1 = -18 + random.gauss(0, 0.15)
        t2 = -20 + random.gauss(0, 0.15)
        if scenario == "drift":  # повільна несправність компресора камери 1
            state["drift"] = min(state["drift"] + 0.08, 8)
        t1 += state["drift"]
        if scenario == "spike":  # одноразовий стрибок (відчинені двері)
            t2 += 6
            state["scenario"] = "normal"
        if scenario == "outlier":  # фізично неможливе значення
            t1 = 85.0
            state["scenario"] = "normal"
        if scenario != "gap":  # gap: датчики мовчать
            sensors.publish("cold/chamber1", json.dumps({"temperature": round(t1, 2)}))
            sensors.publish("cold/chamber2", json.dumps({"temperature": round(t2, 2)}))

        if scenario == "truck_drop":  # обрив без DISCONNECT: брокер надішле Last Will
            sock = truck.socket()
            if sock:
                sock.shutdown(socket.SHUT_RDWR)
            state["scenario"] = "normal"
        elif truck.is_connected():
            lat, lon = route(step)
            truck.publish("cold/truck/data", json.dumps({
                "location": f"{lat:.6f},{lon:.6f}",
                "temperature": round(-17 + random.gauss(0, 0.3), 2),
            }))
            step += 1
        time.sleep(PERIOD)


if __name__ == "__main__":
    main()
