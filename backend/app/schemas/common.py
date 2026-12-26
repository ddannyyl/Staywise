"""Shared validation primitives. DTOs reject unknown fields and lossy counts."""

from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_default=True)


Count = Annotated[int, Field(strict=True, ge=1, le=2147483647)]
NonNegativeCount = Annotated[int, Field(strict=True, ge=0, le=2147483647)]
PositiveNumber = Annotated[Decimal, Field(gt=0, allow_inf_nan=False)]
NonNegativeNumber = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]


def money_input(value: object) -> object:
    if not isinstance(value, (str, Decimal)):
        raise ValueError("money must be supplied as a Decimal string")
    try:
        amount = Decimal(value)
    except InvalidOperation as error:
        raise ValueError("money must be a valid Decimal string") from error
    if not amount.is_finite() or amount < 0:
        raise ValueError("money must be finite and nonnegative")
    return amount


# Apply Decimal constraints before wrapping its parser. Applying finiteness to
# the wrapper instead would use binary floats and reject finite large exponents.
Money = Annotated[Decimal, Field(ge=0, allow_inf_nan=False), BeforeValidator(money_input)]


def aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must include a timezone")
    return value


AwareTime = Annotated[datetime, AfterValidator(aware)]

# SIX ISO 4217 List One, published 2026-09-17, verified 2026-11-20.
# https://www.six-group.com/dam/download/financial-information/data-center/iso-currrency/lists/list-one.xml
# Codes/scales are pinned locally; validation never fetches metadata or converts FX.
_CURRENCIES = set("""
AED AFN ALL AMD AOA ARS AUD AWG AZN BAM BBD BDT BHD BIF BMD BND
BOB BOV BRL BSD BTN BWP BYN BZD CAD CDF CHE CHF CHW CLF CLP CNY COP COU
CRC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP
GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES
KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD
MMK MNT MOP MRU MUR MVR MWK MXN MXV MYR MZN NAD NGN NIO NOK NPR NZD OMR
PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD
SHP SLE SOS SRD SSP STN SVC SYP SZL THB TJS TMT TND TOP TRY TTD TWD TZS
UAH UGX USD USN UYI UYU UYW UZS VED VES VND VUV WST XAD XAF XAG XAU XBA XBB
XBC XBD XCD XCG XDR XOF XPD XPF XPT XSU XTS XUA XXX YER ZAR ZMW ZWG
""".split())
_ZERO_SCALE = set("BIF CLP DJF GNF ISK JPY KMF KRW PYG RWF UGX UYI VND VUV XAF XOF XPF".split())
_THREE_SCALE = set("BHD IQD JOD KWD LYD OMR TND".split())
_FOUR_SCALE = {"CLF", "UYW"}
_NO_MINOR_UNIT = set("XAG XAU XBA XBB XBC XBD XDR XPD XPT XSU XTS XUA XXX".split())


def currency_code(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("currency must be an ISO code")
    value = value.strip().upper()
    if value not in _CURRENCIES:
        raise ValueError("currency must be an ISO 4217 code")
    return value


Currency = Annotated[str, BeforeValidator(currency_code)]


def validate_money(value: Decimal, currency: str | None) -> None:
    """Validate without rounding or silently truncating an amount."""
    if not value.is_finite() or value < 0:
        raise ValueError("money must be finite and nonnegative")
    # Decimal.normalize() applies the ambient context and could round a long
    # invalid input into a valid value. Inspect its exact representation instead.
    digits = list(value.as_tuple().digits)
    exponent = value.as_tuple().exponent
    while len(digits) > 1 and digits[-1] == 0:
        digits.pop()
        exponent += 1
    if len(digits) > 18:
        raise ValueError("money exceeds 18 significant digits")
    if currency is not None and currency not in _NO_MINOR_UNIT and value != 0:
        scale = (
            0 if currency in _ZERO_SCALE else 3 if currency in _THREE_SCALE
            else 4 if currency in _FOUR_SCALE else 2
        )
        if exponent < -scale:
            raise ValueError("money has too many decimal places for its currency")


def concept_id(value: str) -> str:
    # IDs are assigned by normalization/review, not guessed from source phrases.
    if not value or len(value) > 200 or value != value.strip().casefold():
        raise ValueError("amenity ID must be a nonblank lowercase canonical concept")
    if any(not (char.isalnum() or char in "_-") for char in value):
        raise ValueError("amenity ID may contain letters, digits, underscores and hyphens")
    return value


Concept = Annotated[str, AfterValidator(concept_id)]
