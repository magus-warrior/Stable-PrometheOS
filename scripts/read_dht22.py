#!/usr/bin/env python3
import sys
import time

import adafruit_dht
import board


def main() -> int:
    if len(sys.argv) != 2:
        print('ERR')
        return 1
    try:
        pin = int(sys.argv[1])
    except ValueError:
        print('ERR')
        return 1

    dht = adafruit_dht.DHT22(getattr(board, f'D{pin}'))
    for _ in range(3):
        try:
            temp_c = dht.temperature
            hum = dht.humidity
            if hum is not None and temp_c is not None:
                print(f"{temp_c:.1f},{hum:.1f}")
                return 0
        except Exception:
            pass
        time.sleep(2)
    print('ERR')
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
