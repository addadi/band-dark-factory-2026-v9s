"""Pure money, time and value arithmetic (Builder B). All integers."""

LATE_LIMIT = 1800


def travel(a, b):
    return 20 * (abs(a["x"] - b["x"]) + abs(a["y"] - b["y"]))


def blocks(a, b):
    return abs(a["x"] - b["x"]) + abs(a["y"] - b["y"])


def leg_share(nblocks, n):
    """§ Shared travel: each of the n orders on board gets floor(10 * blocks / n)."""
    return 10 * nblocks // n


def split(price, pay):
    """§9 (stage 2): (restaurant, courier, platform) agorot; the three sum to price."""
    restaurant = price * 70 // 100
    courier = min(600 + pay, price - restaurant)
    return restaurant, courier, price - restaurant - courier


def split4(price, pay, two):
    """Stage 4: (restaurant, second_restaurant, courier, platform); `two` for a two-restaurant order."""
    restaurants = price * 70 // 100
    second = restaurants // 2 if two else 0
    courier = min(600 + pay, price - restaurants)
    return restaurants - second, second, courier, price - restaurants - courier


def undelivered_value(price):
    return -(price // 2)


def order_value(price, late):
    """§9 value of a delivery `late` seconds after promised_by."""
    if late <= 0:
        return price
    if late <= LATE_LIMIT:
        return price * (LATE_LIMIT - late) // LATE_LIMIT
    return undelivered_value(price)
