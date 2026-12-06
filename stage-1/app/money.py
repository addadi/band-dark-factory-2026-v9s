"""Pure money, time and value arithmetic (Builder B). All integers."""

LATE_LIMIT = 1800


def travel(a, b):
    return 20 * (abs(a["x"] - b["x"]) + abs(a["y"] - b["y"]))


def split(price, restaurant_loc, dropoff):
    """§9: (restaurant, courier, platform) agorot; the three sum to price."""
    restaurant = price * 70 // 100
    blocks = abs(restaurant_loc["x"] - dropoff["x"]) + abs(restaurant_loc["y"] - dropoff["y"])
    courier = min(600 + 10 * blocks, price - restaurant)
    return restaurant, courier, price - restaurant - courier


def undelivered_value(price):
    return -(price // 2)


def order_value(price, late):
    """§9 value of a delivery `late` seconds after promised_by."""
    if late <= 0:
        return price
    if late <= LATE_LIMIT:
        return price * (LATE_LIMIT - late) // LATE_LIMIT
    return undelivered_value(price)
