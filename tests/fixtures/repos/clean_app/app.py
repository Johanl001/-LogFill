"""A clean application with proper logging everywhere."""

import logging
import requests

logger = logging.getLogger(__name__)


def process_order(order_id: int) -> bool:
    """Process an order with proper error logging."""
    try:
        resp = requests.post('https://payment.example.com', json={'id': order_id})
        resp.raise_for_status()
        return True
    except Exception as exc:
        logger.exception('Payment failed for order: %s', exc)
        return False
