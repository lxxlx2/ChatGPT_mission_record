"""Display only. Ledger values and stored notification bodies keep their precision."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
import re


def display_number(value, *, missing="—", prefix="", plus=False):
    """Round from the first nonzero fractional digit and group the integer."""
    try:
        text = str(value)
        if not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?(?:[Ee][+-]?[0-9]{1,3})?", text):
            return missing
        n = Decimal(text)
        if not n.is_finite() or abs(n.adjusted()) > 999:
            return missing
        if not n:
            return prefix + "0"
        magnitude = n.copy_abs()
        with localcontext() as ctx:
            ctx.prec = max(len(n.as_tuple().digits), n.adjusted() + 1) + 3
            fraction = magnitude % 1
            if fraction:
                magnitude = magnitude.quantize(
                    Decimal(1).scaleb(fraction.adjusted() - 1), rounding=ROUND_HALF_UP
                )
        digits = format(magnitude, ",f")
        if "." in digits:
            digits = digits.rstrip("0").rstrip(".")
        sign = "-" if n < 0 else "+" if plus else ""
        return sign + prefix + digits
    except (InvalidOperation, ValueError, TypeError, OverflowError):
        return missing
